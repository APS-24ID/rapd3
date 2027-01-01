import hashlib
import os
import stat
import sys
from pathlib import Path

import pytest

from rapd3.contract.summaries import validate_summary
from rapd3.runner.job import run_job
from rapd3_pipelines.dimple_refine import DimpleRefine
from rapd3_pipelines.dimple_refine.summary import blocks
from rapd3_pipelines.wrappers import dimple as wrapper
from rapd3_pipelines.wrappers.dimple import DimpleRun, ccp4_environment, read_log

DATA = Path(__file__).with_name("data")
MXI_JOB = "6b1f80000000000000000001"
PROJECT = "6b1f80000000000000000002"
RECORD = "ab" * 32


@pytest.fixture
def fake_dimple(tmp_path, monkeypatch):
    """The stand-in dimple first on the PATH, CCP4 not set up."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "dimple"
    script.write_text(
        f"#!{sys.executable}\nimport runpy, sys\n"
        f"sys.argv[0] = {str(DATA / 'fake_dimple.py')!r}\n"
        f"runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    for name in ("CCP4", "FAKE_DIMPLE_FAIL", "FAKE_DIMPLE_MR", "FAKE_DIMPLE_NEED_CCP4"):
        monkeypatch.delenv(name, raising=False)
    wrapper._ccp4_environment.cache_clear()
    return bin_dir


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _job(tmp_path, **change):
    merged, model = tmp_path / "merged.mtz", tmp_path / "start.cif"
    merged.write_bytes(b"merged reflections")
    model.write_text("data_start\n")
    inputs = [
        {
            "as": "merged",
            "kind": "result",
            "job_id": MXI_JOB,
            "role": "merged",
            "sha256": _sha(merged),
            "record_hash": RECORD,
            "path": str(merged),
        },
        {
            "as": "model",
            "kind": "project_file",
            "project_id": PROJECT,
            "name": "start.cif",
            "sha256": _sha(model),
            "path": str(model),
        },
    ]
    for item in inputs:
        item.update(change.get(item["as"], {}))
    return {
        "job_id": "6b1f80000000000000000003",
        "requester": {"kind": "person", "id": "x"},
        "settings": change.get("settings", {}),
        "inputs": [i for i in inputs if i["as"] not in change.get("drop", ())],
    }


def test_a_model_is_placed_refined_and_its_blobs_measured(tmp_path, fake_dimple):
    done = run_job(DimpleRefine, _job(tmp_path), tmp_path / "work")
    assert done.outcome == "succeeded", done.problems
    d = done.document
    s = d["summary"]
    validate_summary("fit-ligand/1", s)
    assert s["model"] == {
        "sha256": _sha(tmp_path / "start.cif"),
        "project_id": PROJECT,
        "file_name": "start.cif",
        "placement": "rigid_body",
        "program": "refmac5",
    }
    r = s["refinement"]
    assert r["r_work"] == {"before": 0.31, "after": 0.2}
    assert r["r_free"] == {"before": 0.33, "after": 0.23}
    assert (r["rmsd_bonds"], r["rmsd_angles"], r["d_high"], r["cycles"]) == (0.012, 1.8, 1.5, 12)
    assert (r["program"], r["version"]) == ("refmacat", "5.8.0431")
    assert s["free_set"] == {"kind": "fresh"}
    first = s["blobs"][0]
    assert first["score"] == 50.0 and first["peak_sigma"] > 2 * s["blobs"][1]["peak_sigma"]
    assert first["volume"] == pytest.approx(100 * 27000 / 216000)
    assert first["nearest"][0]["name"] == "SER"  # the water at the blob is left out
    assert [b["score"] for b in s["blobs"]] == [50.0, 20.0]
    assert {f["role"] for f in d["files"]} == {"model", "map_coefficients", "log"}
    p = d["provenance"]
    assert p["lineage"] == [MXI_JOB]
    assert [i["kind"] for i in p["inputs"]] == ["result", "project_file"]
    assert p["inputs"][0] == {
        "kind": "result",
        "job_id": MXI_JOB,
        "role": "merged",
        "sha256": _sha(tmp_path / "merged.mtz"),
        "record_hash": RECORD,
    }
    assert [(c["name"], c["version"]) for c in p["execution"]["programs"]] == [("dimple", "2.7")]
    command = p["execution"]["programs"][0]["command"]
    assert command[1:3] == ["-R", "-"]  # the reduction's own free-R flags
    by_cycle, viewer = d["blocks"]
    assert viewer["type"] == "viewer3d"
    assert by_cycle["title"] == "R and R-free by cycle"
    figure = by_cycle["figure"]
    # One axis: the second refinement starts from the last cycle of the first
    assert [t["name"] for t in figure["data"]] == ["R", "R-free"]
    assert figure["data"][0]["x"] == [0, 1, 2, 3, 4]
    assert figure["data"][0]["y"] == [0.31, 0.27, 0.25, 0.21, 0.2]
    assert figure["data"][1]["y"] == [0.33, 0.3, 0.28, 0.24, 0.23]
    said = figure["layout"]["xaxis"]["title"]["text"]
    assert said == "Cycle: 2 jelly-body, then 2 restrained"


def test_without_r_by_cycle_there_is_only_the_viewer(tmp_path):
    run = DimpleRun(tmp_path, {"refmacat jelly": {"free_r": 0.3, "overall_r": 0.25}})
    assert [b["type"] for b in blocks(run)] == ["viewer3d"]


def test_molecular_replacement_is_recorded_as_the_placement(tmp_path, fake_dimple, monkeypatch):
    monkeypatch.setenv("FAKE_DIMPLE_MR", "1")
    done = run_job(DimpleRefine, _job(tmp_path), tmp_path / "work")
    assert done.document["summary"]["model"]["placement"] == "molecular_replacement"
    assert done.document["summary"]["model"]["program"] == "phaser"


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("No phaser solution", "model_did_not_fit"),
        ("Model too big to fit in the unit cell", "cell_mismatch"),
    ],
)
def test_dimple_saying_no_is_a_negative_answer(tmp_path, fake_dimple, monkeypatch, message, reason):
    monkeypatch.setenv("FAKE_DIMPLE_FAIL", message)
    done = run_job(DimpleRefine, _job(tmp_path), tmp_path / "work")
    assert done.outcome == "negative", done.problems
    assert done.document["summary"]["negative"] == {"reason": reason, "message": message}
    assert [f["role"] for f in done.document["files"]] == ["log"]


def test_other_trouble_fails_the_job_with_dimples_reason(tmp_path, fake_dimple, monkeypatch):
    monkeypatch.setenv("FAKE_DIMPLE_FAIL", "No intensity (IMEAN) column in the MTZ file")
    done = run_job(DimpleRefine, _job(tmp_path), tmp_path / "work")
    assert done.outcome == "failed"
    assert done.document["step"] == "dimple"
    assert done.document["reason"] == "No intensity (IMEAN) column in the MTZ file"


def test_inputs_are_checked_before_anything_runs(tmp_path, fake_dimple):
    done = run_job(DimpleRefine, _job(tmp_path, drop=("model",)), tmp_path / "a")
    assert (done.outcome, done.document["step"]) == ("failed", "inputs")
    assert done.document["reason"] == "no input 'model': a project file or a result's model"
    done = run_job(DimpleRefine, _job(tmp_path, merged={"sha256": "0" * 64}), tmp_path / "b")
    assert done.document["reason"] == "input 'merged': merged.mtz is not the file its sha256 names"
    done = run_job(DimpleRefine, _job(tmp_path, merged={"role": "unmerged"}), tmp_path / "c")
    assert done.document["reason"] == "input 'merged' is not a result's merged"
    assert done.document["programs"] == []


def test_ccp4s_environment_is_taken_from_its_setup_script(tmp_path, fake_dimple, monkeypatch):
    (fake_dimple / "ccp4.setup-sh").write_text(f'export CCP4="{tmp_path}"\nexport CLIBD=/lib\n')
    monkeypatch.setenv("FAKE_DIMPLE_NEED_CCP4", "1")
    assert ccp4_environment()["CCP4"] == str(tmp_path)
    done = run_job(DimpleRefine, _job(tmp_path), tmp_path / "work")
    assert done.outcome == "succeeded", done.problems
    monkeypatch.setenv("CCP4", "/elsewhere")
    assert ccp4_environment() == {}


def test_without_ccp4s_environment_the_job_says_so(tmp_path, fake_dimple, monkeypatch):
    monkeypatch.setenv("FAKE_DIMPLE_NEED_CCP4", "1")
    monkeypatch.setenv("FAKE_DIMPLE_VERSION", "")
    done = run_job(DimpleRefine, _job(tmp_path), tmp_path / "work")
    assert done.outcome == "failed"
    assert "is CCP4 set up?" in done.document["reason"]


def test_dimples_log_is_read_section_by_section(tmp_path):
    path = tmp_path / "dimple.log"
    path.write_text(
        "# comment\n[workflow]\nversion: 2.7\n\n[refmac5 rigid]\nncyc: 10\n"
        "args: HKLIN a.mtz\n  XYZIN b.pdb\n# note\n[refmac5 rigid]\noutput_cell: (1.0, 2.5)\n"
    )
    log = read_log(path)
    assert list(log) == ["workflow", "refmac5 rigid", "refmac5 rigid #2"]
    assert log["refmac5 rigid"]["ncyc"] == 10
    assert log["refmac5 rigid"]["args"] == "HKLIN a.mtz\nXYZIN b.pdb"
    assert log["refmac5 rigid #2"]["output_cell"] == [1.0, 2.5]


# The reference free set (decision 31)


def _reflections(path, *, d_min=2.0, flags=None, sg="P 21 21 21", cell=(30, 40, 50, 90, 90, 90)):
    """A small merged MTZ; `flags(index)` gives each FreeR_flag, else none."""
    import gemmi
    import numpy as np

    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = gemmi.SpaceGroup(sg)
    mtz.set_cell_for_all(gemmi.UnitCell(*cell))
    mtz.add_dataset("x")
    mtz.add_column("F", "F")
    if flags:
        mtz.add_column("FreeR_flag", "I")
    hkl = gemmi.make_miller_array(mtz.cell, mtz.spacegroup, d_min)
    rows = [[*h, 10.0, *([flags(i)] if flags else [])] for i, h in enumerate(hkl.tolist())]
    mtz.set_data(np.array(rows, dtype=np.float32))
    mtz.write_to_file(str(path))
    return path


def _flags(path):
    import gemmi
    import numpy as np

    mtz = gemmi.read_mtz_file(str(path))
    return dict(
        zip(
            map(tuple, np.array(mtz.make_miller_array()).tolist()),
            np.array(mtz.column_with_label("FreeR_flag")).tolist(),
            strict=True,
        )
    )


def test_phenix_flags_are_rewritten_as_ccp4s_and_counted(tmp_path):
    from rapd3_pipelines.dimple_refine.free_set import prepare

    data = _reflections(tmp_path / "data.mtz", d_min=1.5)
    reference = _reflections(tmp_path / "ref.mtz", d_min=2.5, flags=lambda i: i % 10 == 3)
    ready = prepare(reference, data, tmp_path / "ready.mtz")
    assert (ready.column, ready.test_value) == ("FreeR_flag", 1)
    assert ready.test_fraction == pytest.approx(0.1, abs=0.01)
    before, after = _flags(reference), _flags(tmp_path / "ready.mtz")
    assert after.keys() == before.keys()
    assert all((after[h] == 0) == (before[h] == 1) for h in before)  # the same test set
    assert max(after.values()) == 9  # so CCP4 extends it at 1 in 10
    assert ready.copied == len(before)
    assert ready.copied + ready.extended == len(_flags_or_hkl(data))


def _flags_or_hkl(path):
    import gemmi

    return gemmi.read_mtz_file(str(path)).make_miller_array()


def test_ccp4_flags_and_mmcif_structure_factors_are_read(tmp_path):
    import gemmi

    from rapd3_pipelines.dimple_refine.free_set import prepare

    data = _reflections(tmp_path / "data.mtz")
    ccp4 = _reflections(tmp_path / "ccp4.mtz", flags=lambda i: i % 20)
    ready = prepare(ccp4, data, tmp_path / "a.mtz")
    assert ready.test_value == 0 and ready.extended == 0
    cif = tmp_path / "1abc-sf.cif"
    cif.write_text(gemmi.MtzToCif().write_cif_to_string(gemmi.read_mtz_file(str(ccp4))))
    ready = prepare(cif, data, tmp_path / "b.mtz")
    assert ready.test_value == 0 and ready.test_fraction == pytest.approx(0.05, abs=0.01)
    assert {h for h, v in _flags(tmp_path / "b.mtz").items() if v == 0} == {
        h for h, v in _flags(ccp4).items() if v == 0
    }


@pytest.mark.parametrize(
    ("reference", "message"),
    [
        (dict(sg="P 2 2 2"), "point group"),  # the same point group is fine
        (dict(sg="P 1 21 1", cell=(30, 40, 50, 90, 100, 90)), "point group 2"),
        (dict(cell=(33, 40, 50, 90, 90, 90)), "cell a is 33.00"),
        (dict(flags=lambda i: 1), "the same free-R flag"),
        (dict(flags=lambda i: i % 2), "50.0% of reflections"),
        (dict(flags=None), "no free-R flags"),
    ],
)
def test_a_reference_that_cannot_serve_is_refused(tmp_path, reference, message):
    from rapd3_pipelines.dimple_refine.free_set import FreeSetError, prepare

    data = _reflections(tmp_path / "data.mtz")
    options = {"flags": lambda i: i % 20} | reference
    path = _reflections(tmp_path / "ref.mtz", **options)
    if message == "point group":
        prepare(path, data, tmp_path / "ready.mtz")
        return
    with pytest.raises(FreeSetError, match=message):
        prepare(path, data, tmp_path / "ready.mtz")
    garbage = tmp_path / "garbage.cif"
    garbage.write_text("data_x\n_cell.length_a 30\n")
    with pytest.raises(FreeSetError, match="holds no reflections"):
        prepare(garbage, data, tmp_path / "ready.mtz")


def _with_reference(tmp_path, reference):
    job = _job(tmp_path)
    merged = _reflections(tmp_path / "merged.mtz", d_min=1.5)
    job["inputs"][0]["sha256"] = _sha(merged)
    job["inputs"].append(
        {
            "as": "free_set",
            "kind": "project_file",
            "project_id": PROJECT,
            "name": reference.name,
            "sha256": _sha(reference),
            "path": str(reference),
        }
    )
    return job


def test_a_reference_free_set_is_copied_extended_and_recorded(tmp_path, fake_dimple):
    reference = _reflections(tmp_path / "refined.mtz", d_min=2.5, flags=lambda i: i % 10 == 3)
    done = run_job(DimpleRefine, _with_reference(tmp_path, reference), tmp_path / "work")
    assert done.outcome == "succeeded", done.problems
    s = done.document["summary"]
    validate_summary("fit-ligand/1", s)
    copied = len(_flags(reference))
    assert s["free_set"] == {
        "kind": "reference",
        "sha256": _sha(reference),
        "project_id": PROJECT,
        "file_name": "refined.mtz",
        "copied": copied,
        "extended": len(_flags_or_hkl(tmp_path / "merged.mtz")) - copied,
    }
    p = done.document["provenance"]
    assert [i.get("name") for i in p["inputs"]] == [None, "start.cif", "refined.mtz"]
    command = p["execution"]["programs"][0]["command"]
    assert command[1] == "-R" and command[2].endswith("reference-free.mtz")


def test_a_reference_in_another_crystal_form_fails_the_job_before_dimple(tmp_path, fake_dimple):
    reference = _reflections(
        tmp_path / "other.mtz", flags=lambda i: i % 20, cell=(36, 40, 50, 90, 90, 90)
    )
    done = run_job(DimpleRefine, _with_reference(tmp_path, reference), tmp_path / "work")
    assert done.outcome == "failed"
    assert done.document["step"] == "free set"
    assert "cell a is 36.00" in done.document["reason"]
    assert not (tmp_path / "work" / "dimple").exists()


def _twinnable(path, *, op=None, flags=True, amplitudes=True, seed=0):
    """P 4 data, whose other setting is k,h,-l (-h,k,-l): intensities random but fixed per
    reflection, so a reference and the data agree only in the same setting."""
    import gemmi
    import numpy as np

    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = gemmi.SpaceGroup("P 4")
    mtz.set_cell_for_all(gemmi.UnitCell(40, 40, 60, 90, 90, 90))
    mtz.add_dataset("x")
    columns = [("IMEAN", "J")] if amplitudes else []
    columns += [("FreeR_flag", "I")] if flags else []
    for label, kind in columns:
        mtz.add_column(label, kind)
    hkl = gemmi.make_miller_array(mtz.cell, mtz.spacegroup, 2.5).tolist()
    rows = []
    for i, h in enumerate(hkl):
        value = np.random.default_rng(abs(hash(tuple(h))) % 2**32).random()
        row = [*(op.apply_to_hkl(h) if op else h)]
        row += [value] if amplitudes else []
        row += [i % 20] if flags else []
        rows.append(row)
    mtz.set_data(np.array(rows, dtype=np.float32))
    mtz.write_to_file(str(path))
    return path


def _tests(path):
    return {h for h, v in _flags(path).items() if v == 0}


def test_a_reference_indexed_the_other_way_is_reindexed_to_match(tmp_path):
    import gemmi

    from rapd3_pipelines.dimple_refine.free_set import prepare

    data = _twinnable(tmp_path / "data.mtz", flags=False)
    same = prepare(_twinnable(tmp_path / "same.mtz"), data, tmp_path / "a.mtz")
    other = _twinnable(tmp_path / "other.mtz", op=gemmi.Op("y,x,-z"))
    flipped = prepare(other, data, tmp_path / "b.mtz")
    assert same.settings == flipped.settings == ["-h,k,-l"]  # k,h,-l, as gemmi writes it
    assert same.reindexed is None and same.correlations["h,k,l"] == 1.0
    assert flipped.reindexed == "-h,k,-l" and flipped.correlations["-h,k,-l"] == 1.0
    assert _tests(tmp_path / "a.mtz") == _tests(tmp_path / "b.mtz")


def test_without_amplitudes_the_indexing_is_left_and_said_to_be_unchecked(tmp_path):
    from rapd3_pipelines.dimple_refine.free_set import prepare

    data = _twinnable(tmp_path / "data.mtz", flags=False)
    ready = prepare(_twinnable(tmp_path / "r.mtz", amplitudes=False), data, tmp_path / "a.mtz")
    assert ready.unchecked and ready.reindexed is None
    plain = prepare(
        _reflections(tmp_path / "p.mtz", flags=lambda i: i % 20),
        _reflections(tmp_path / "d.mtz"),
        tmp_path / "b.mtz",
    )
    assert plain.settings == [] and not plain.unchecked  # P 21 21 21: nothing to check


def test_the_summary_says_when_the_reference_was_reindexed(tmp_path, fake_dimple):
    import gemmi

    reference = _twinnable(tmp_path / "refined.mtz", op=gemmi.Op("y,x,-z"))
    job = _with_reference(tmp_path, reference)
    merged = _twinnable(tmp_path / "merged.mtz", flags=False)
    job["inputs"][0]["sha256"] = _sha(merged)
    done = run_job(DimpleRefine, job, tmp_path / "work")
    assert done.outcome == "succeeded", done.problems
    free = done.document["summary"]["free_set"]
    validate_summary("fit-ligand/1", done.document["summary"])
    assert (free["indexing"], free["reindexed"]) == ("reindexed", "-h,k,-l")
