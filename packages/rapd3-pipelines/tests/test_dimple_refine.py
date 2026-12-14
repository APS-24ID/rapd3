import hashlib
import os
import stat
import sys
from pathlib import Path

import pytest

from rapd3.contract.summaries import validate_summary
from rapd3.runner.job import run_job
from rapd3_pipelines.dimple_refine import DimpleRefine
from rapd3_pipelines.wrappers import dimple as wrapper
from rapd3_pipelines.wrappers.dimple import ccp4_environment, read_log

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
    assert [b["type"] for b in d["blocks"]] == ["keyvalue", "table", "viewer3d"]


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
    assert done.document["reason"] == "no input 'model' (project_file)"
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
