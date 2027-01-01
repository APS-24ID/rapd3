import hashlib
import json
import os
import stat
import sys
from pathlib import Path

import gemmi
import numpy as np
import pytest

from rapd3.contract.summaries import validate_summary
from rapd3.runner.job import run_job
from rapd3_pipelines.dimple_refine.free_set import flagged, prepare
from rapd3_pipelines.sherd_place import SherdPlace
from rapd3_pipelines.sherd_place.summary import blocks
from rapd3_pipelines.wrappers import dimple as dimple_wrapper
from rapd3_pipelines.wrappers.sherd import Sherd, SherdRun, installed_version

DATA = Path(__file__).with_name("data")
MXI_JOB = "6b1f80000000000000000001"
PROJECT = "6b1f80000000000000000002"
COMMIT = "fdf77a2c0ffee000000000000000000000000000"


@pytest.fixture
def fake_sherd(tmp_path, monkeypatch):
    """The stand-in sherd first on the PATH, in an environment as uv installs it."""
    environment = tmp_path / "tools" / "sherd"
    info = environment / "lib" / "python3.12" / "site-packages" / "sherd-0.0.1.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.4\nName: sherd\nVersion: 0.0.1\n")
    (info / "direct_url.json").write_text(json.dumps({"vcs_info": {"commit_id": COMMIT}}))
    script = environment / "bin" / "sherd"
    script.parent.mkdir()
    script.write_text(
        f"#!{sys.executable}\nimport runpy, sys\n"
        f"sys.argv[0] = {str(DATA / 'fake_sherd.py')!r}\n"
        f"runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "sherd").symlink_to(script)  # as uv links a tool's commands
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")
    for name in ("CCP4", "FAKE_SHERD_FAIL", "FAKE_SHERD_MR", "FAKE_SHERD_STATUS"):
        monkeypatch.delenv(name, raising=False)
    dimple_wrapper._ccp4_environment.cache_clear()
    return bin_dir


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _merged(path, flags=None, n=8):
    """Merged data in P1, its flags its own; every reflection to index n."""
    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = gemmi.find_spacegroup_by_name("P 1")
    mtz.set_cell_for_all(gemmi.UnitCell(30, 31, 32, 90, 95, 100))
    mtz.add_dataset("d")
    for label, kind in (("IMEAN", "J"), ("SIGIMEAN", "Q"), ("FreeR_flag", "I")):
        mtz.add_column(label, kind)
    hkl = [(h, k, m) for h in range(-n, n + 1) for k in range(-n, n + 1) for m in range(1, n + 1)]
    rows = [[*x, 100 + i, 1, (flags or (lambda i: 5))(i)] for i, x in enumerate(hkl)]
    mtz.set_data(np.array(rows, dtype=np.float32))
    mtz.write_to_file(str(path))
    return path


def _job(tmp_path, free_set=None):
    merged, model = _merged(tmp_path / "merged.mtz"), tmp_path / "start.cif"
    model.write_text("data_start\n")
    result = {"as": "merged", "kind": "result", "job_id": MXI_JOB, "role": "merged"}
    inputs = [result | {"sha256": _sha(merged), "record_hash": "ab" * 32, "path": str(merged)}]
    for name, path in (("model", model), ("free_set", free_set)):
        if path:
            file = {"as": name, "kind": "project_file", "project_id": PROJECT}
            inputs.append(file | {"name": path.name, "sha256": _sha(path), "path": str(path)})
    requester = {"kind": "person", "id": "x"}
    job = {"job_id": "6b1f80000000000000000003", "requester": requester, "settings": {}}
    return job | {"inputs": inputs}


def _run(tmp_path, **job):
    return run_job(SherdPlace, _job(tmp_path, **job), tmp_path / "work")


def test_a_model_is_placed_and_the_summary_is_as_dimple_s(tmp_path, fake_sherd):
    done = _run(tmp_path)
    assert done.outcome == "succeeded", done.problems
    s = done.document["summary"]
    validate_summary("fit-ligand/1", s)
    assert (s["model"]["placement"], s["model"]["program"]) == ("rigid_body", "sherd")
    r = s["refinement"]
    # On all reflections, as REFMAC's: not Servalcat's own 0.18 and 0.21.
    assert (r["r_work"]["after"], r["r_free"]["after"]) == (0.2, 0.23)
    assert r["r_work"].get("before") is None
    assert (r["rmsd_bonds"], r["d_high"], r["cycles"]) == (0.012, 1.5, 10)
    assert r.get("rmsd_angles") is None  # NaN in the report
    assert (r["program"], r["version"]) == ("servalcat", "0.4.142")
    assert s["free_set"] == {"kind": "fresh"} and s["extras"]["sherd.status"] == "ok"
    # By electrons, as the contract orders blobs; sherd's own order is in the table.
    assert [b["score"] for b in s["blobs"]] == [40.0, 15.4]
    # What sherd says of each, in the blobs' order, not its own
    assert s["extras"]["sherd.looks_like"] == ["protein missing from the model", "ligand-sized"]
    assert s["blobs"][1]["nearest"][0]["name"] == "SER"
    assert s["blobs"][1]["peak_sigma"] > 2 * s["blobs"][0]["peak_sigma"]
    roles = {f["role"] for f in done.document["files"]}
    assert roles == {"model", "map_coefficients", "log", "report"}
    fits, by_cycle, table, removed, viewer = done.document["blocks"]
    items = {i["label"]: i["value"] for i in fits["items"]}
    assert fits["title"] == "Does the model fit?"
    assert items["sherd's verdict"] == "trusts the model"
    assert items["Chain A, correlation with its density"] == 0.98
    assert items["Restraints broken"] == "9 angles, 1 torsion; the worst at LYS A163"
    assert items["Twinning"] == "not suspected"
    assert by_cycle["figure"]["data"][0]["y"] == [0.25, 0.2, 0.18]
    columns = [c["label"] for c in table["columns"]]
    assert columns[6:] == ["Anomalous (Z)", "Volume", "Nearest", "Distance to it"]
    assert table["rows"][0][6:] == [1.3, 37.7, "A 36(SER)", 2.8]
    assert [row[0] for row in table["rows"]] == ["ligand-sized", "protein missing from the model"]
    assert removed["text"] == "A 301 TLA" and viewer["type"] == "viewer3d"
    (program,) = done.document["provenance"]["execution"]["programs"]
    assert (program["name"], program["version"]) == ("sherd", "0.0.1+fdf77a2")


def test_every_site_is_in_the_table_and_a_sparse_report_gives_what_it_can(tmp_path):
    site = {"label": "minor", "centroid": [1.0, 2.0, -0.01], "peak": [1.0, 2.0, 0.0]}
    run = SherdRun(tmp_path, {"status": "ok", "sites": [site] * 25})
    fits, table, viewer = blocks(run)
    assert [i["label"] for i in fits["items"]] == ["sherd's verdict"]
    assert len(table["rows"]) == 25 and table["rows"][0][5] == "1.0, 2.0, 0.0"
    assert viewer["type"] == "viewer3d"


def test_a_model_sherd_does_not_trust_is_a_result_that_says_so(tmp_path, fake_sherd, monkeypatch):
    monkeypatch.setenv("FAKE_SHERD_STATUS", "suspect")  # and it exits with 2
    done = _run(tmp_path)
    assert done.outcome == "succeeded", done.problems
    assert done.document["summary"]["extras"]["sherd.status"] == "suspect"
    first = done.document["blocks"][0]
    assert first["title"] == "sherd does not trust this model"
    assert first["text"] == "chain A does not fit its density"


def test_no_density_is_listed_where_r_free_is_too_high(tmp_path, fake_sherd, monkeypatch):
    monkeypatch.setenv("FAKE_SHERD_STATUS", "bad_rfree")
    done = _run(tmp_path)
    assert done.outcome == "succeeded", done.problems
    assert done.document["summary"]["blobs"] == []
    assert "too high" in done.document["blocks"][0]["text"]


def test_molecular_replacement_is_recorded_as_the_placement(tmp_path, fake_sherd, monkeypatch):
    monkeypatch.setenv("FAKE_SHERD_MR", "1")
    model = _run(tmp_path).document["summary"]["model"]
    assert (model["placement"], model["program"]) == ("molecular_replacement", "phaser")


@pytest.mark.parametrize(
    ("fail", "code", "outcome", "reason"),
    [
        ("no_solution", 1, "negative", "model_did_not_fit"),
        ("too_big", 1, "negative", "cell_mismatch"),
        ("timeout", 1, "failed", None),  # one search gave no answer: not the crystal's
        ("broken", 1, "failed", None),
        ("no_solution", 137, "failed", None),  # killed
    ],
)
def test_the_crystal_s_no_is_told_from_trouble(
    tmp_path, fake_sherd, monkeypatch, fail, code, outcome, reason
):
    monkeypatch.setenv("FAKE_SHERD_FAIL", fail)
    monkeypatch.setenv("FAKE_SHERD_CODE", str(code))
    done = _run(tmp_path)
    assert done.outcome == outcome
    if reason:
        assert done.document["summary"]["negative"]["reason"] == reason
        assert "servalcat's log" in (tmp_path / "work" / "sherd-run.log").read_text()


def test_a_reference_free_set_goes_in_with_the_data(tmp_path, fake_sherd):
    reference = _merged(tmp_path / "reference.mtz", flags=lambda i: i % 20, n=6)
    done = _run(tmp_path, free_set=reference)
    assert done.outcome == "succeeded", done.problems
    free = done.document["summary"]["free_set"]
    assert (free["kind"], free["file_name"]) == ("reference", "reference.mtz")
    assert free["copied"] == 13 * 13 * 6 and free["extended"] == 17 * 17 * 8 - 13 * 13 * 6
    command = done.document["provenance"]["execution"]["programs"][0]["command"]
    assert command[2].endswith("merged-reference-free.mtz")


def test_reflections_the_reference_lacks_are_flagged_by_their_index(tmp_path):
    reference = _merged(tmp_path / "reference.mtz", flags=lambda i: i % 20, n=6)
    merged = _merged(tmp_path / "merged.mtz")
    ready = prepare(reference, merged, tmp_path / "ready.mtz")

    def flags(source, out):
        mtz = gemmi.read_mtz_file(str(flagged(ready, source, tmp_path / out)))
        values = np.array(mtz.column_with_label("FreeR_flag"), dtype=int)
        assert np.array_equal(
            np.array(mtz.column_with_label("IMEAN")),
            np.array(gemmi.read_mtz_file(str(source)).column_with_label("IMEAN")),
        )
        return dict(zip(map(tuple, mtz.make_miller_array().tolist()), values, strict=True))

    given = flags(merged, "a.mtz")
    ours = gemmi.read_mtz_file(str(reference))
    theirs = np.array(ours.column_with_label("FreeR_flag"), dtype=int) == 0
    for hkl, test in zip(map(tuple, ours.make_miller_array().tolist()), theirs, strict=True):
        assert (given[hkl] == 0) == test
    added = [f for h, f in given.items() if max(map(abs, h)) > 6]
    assert 0.02 < sum(f == 0 for f in added) / len(added) < 0.08
    larger = flags(_merged(tmp_path / "larger.mtz", n=9), "b.mtz")
    assert all(larger[h] == f for h, f in given.items())  # the same in another dataset


def test_the_version_is_what_was_installed(fake_sherd, tmp_path):
    assert installed_version() == "0.0.1+fdf77a2"
    info = next((tmp_path / "tools").rglob("direct_url.json"))
    info.unlink()  # from an index, not from git
    assert installed_version() == "0.0.1"
    assert installed_version("no-such-sherd") is None


def test_a_worker_without_ccp4_says_so(fake_sherd):
    assert "needs CCP4" in Sherd.problem()
    phaser = fake_sherd / "phaser"
    phaser.write_text("#!/bin/sh\n")
    phaser.chmod(0o755)
    assert Sherd.problem() is None
