"""A snapshot's strategy, with stand-ins for mxi, DIALS and rapd3-strategy (ADR 0025)."""

import json
import stat
import sys
from pathlib import Path

import h5py
import numpy as np
import pytest
from pydantic import ValidationError

from rapd3.contract.summaries import validate_summary
from rapd3.runner.job import run_job
from rapd3_pipelines.mxi_characterise import Hardware, MxiCharacterise, Settings
from rapd3_pipelines.mxi_characterise.strategy import best_setting, move_beam, same_cell
from rapd3_pipelines.wrappers.dials import read_experiment

DATA = Path(__file__).with_name("data")
PAIR = [{"start": 290.0, "width": 1.0, "images": 1}, {"start": 380.0, "width": 1.0, "images": 1}]
SENT = {"wedges": PAIR, "exposure": 0.05, "transmission": 25.0}
DIALS = ("version", "import", "find_spots", "index", "refine_bravais_settings", "reindex")
LIMITS = [
    *("distance_limits", "min_exposure", "max_speed"),
    *("min_transmission", "min_oscillation", "max_time"),
]


@pytest.fixture
def programs(tmp_path, monkeypatch):
    """The stand-ins, and nothing else a machine may have: its own DIALS is not found."""
    folder = tmp_path / "bin"
    folder.mkdir()
    names = {f"dials.{step}": "fake_strategy.py" for step in (*DIALS, "refine", "integrate")}
    names |= {"rapd3-strategy": "fake_strategy.py", "mxi": "fake_mxi_characterise.py"}
    for name, script in names.items():
        path = folder / name
        argv = [str(DATA / script), *([name] if name != "mxi" else [])]
        path.write_text(
            f"#!{sys.executable}\nimport runpy, sys\nsys.argv[:1] = {argv!r}\n"
            f"runpy.run_path(sys.argv[0], run_name='__main__')\n"
        )
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    monkeypatch.setenv("CCP4", str(tmp_path))
    monkeypatch.folder = folder
    return monkeypatch


def master(tmp_path: Path, omega=(90.0, 91.0)) -> Path:
    folder = tmp_path / "data"
    folder.mkdir()
    path = folder / "x_sn1.nxs"
    with h5py.File(path, "w") as f:
        f["entry/data/data"] = np.zeros((len(omega), 4, 4), dtype=np.uint32)
        f["entry/sample/transformations/omega"] = np.array(omega)
    return path


def run(tmp_path: Path, omega=(90.0, 91.0), **settings):
    job = {
        "job_id": "j1",
        "requester": {"kind": "person", "id": "p"},
        "settings": SENT | settings,
        "dataset": {"dataset_id": "d1", "master": str(master(tmp_path, omega))},
    }
    done = run_job(MxiCharacterise, job, tmp_path / "work")
    if done.outcome != "failed":
        validate_summary("characterise/1", done.document["summary"])
    return done


def calls(tmp_path: Path, program: str) -> list[str]:
    path = tmp_path / "work" / "strategy" / "calls.txt"
    lines = path.read_text().splitlines() if path.is_file() else []
    return [x for x in lines if x.split()[0] == program]


def test_a_pair_is_integrated_together_and_planned_from(programs, tmp_path):
    done = run(tmp_path)
    assert done.outcome == "succeeded", done.problems
    summary = done.document["summary"]
    assert summary["lattice"]["lattice"]["lattice"] == "tP" and "strategy_missing" not in summary
    plan = summary["strategy"]
    assert plan["point_group"] == "4" and plan["from_images"] == [1, 2]
    native = plan["native"]
    assert (native["start"], native["range"], native["images"]) == (211.0, 94.0, 940)
    assert native["transmission"] == 6.25 and native["completeness"] == 99.66  # percent
    assert native["d_cc_half"] is None  # not reported, not zero
    assert plan["assumed_limits"] == LIMITS
    assert plan["notes"] == ["no flux: no dose is computed"]  # the plans' own not twice
    # each image at the collection's angle, not the master's
    imports = calls(tmp_path, "dials.import")
    assert "image_range=1,1 geometry.scan.oscillation=290,1" in imports[0]
    assert "image_range=2,2 geometry.scan.oscillation=380,1" in imports[1]
    (index,) = calls(tmp_path, "dials.index")
    assert "joint_indexing=True" in index and "unit_cell=57.700,57.660,149.800" in index
    (planned,) = calls(tmp_path, "rapd3-strategy")
    assert "--snapshot-exposure 0.05 --snapshot-transmission 0.25" in planned  # a fraction
    log = (tmp_path / "work" / "mxi.log").read_text()
    assert "==== dials.integrate" in log and "==== rapd3-strategy plan" in log
    assert not list((tmp_path / "work" / "strategy").glob("*.refl"))
    execution = done.document["provenance"]["execution"]
    names = {p["name"] for p in execution["programs"]}
    assert {"mxi", "dials.integrate", "rapd3-strategy"} <= names


def test_the_site_s_limits_and_beam_centre_are_used(programs, tmp_path):
    hardware = {"distance_limits": [120, 900], "min_transmission": 0.5, "max_time": 0}
    done = run(tmp_path, hardware=hardware, beam_centre=[151.0, 158.5], space_group="P41212")
    assert done.document["summary"]["strategy"]["assumed_limits"] == [
        *("min_exposure", "max_speed", "min_oscillation")
    ]
    (planned,) = calls(tmp_path, "rapd3-strategy")
    assert "--distance-limits 120 900" in planned and "--min-transmission 0.005" in planned
    assert "--max-time 0" in planned and "--space-group P41212" in planned
    wedge = json.loads((tmp_path / "work" / "strategy" / "wedge1.expt").read_text())
    assert read_experiment(wedge)["beam_centre"] == pytest.approx([151.0, 158.5])


def test_a_limit_the_site_guessed_is_used_and_still_named(programs, tmp_path):
    hardware = {"distance_limits": [120, 900], "min_exposure": 0.01, "max_time": 0}
    done = run(tmp_path, hardware=hardware | {"guessed": ["max_time", "distance_limits"]})
    assert done.document["summary"]["strategy"]["assumed_limits"] == [
        k for k in LIMITS if k != "min_exposure"
    ]
    (planned,) = calls(tmp_path, "rapd3-strategy")
    assert "--distance-limits 120 900" in planned and "--max-time 0" in planned


def test_every_limit_can_be_marked_as_guessed():
    assert {*Hardware.model_fields} - {"guessed"} == {*Settings.hardware_names()}
    with pytest.raises(ValidationError):
        Hardware(guessed=["max_sped"])


@pytest.mark.parametrize("together", [None, [0.95, 0.6]])
def test_where_the_pair_does_not_index_together_the_better_image_does(programs, tmp_path, together):
    indexed = {"indexed0-1.expt": together, "indexed0.expt": 0.8, "indexed1.expt": 0.9}
    programs.setenv("FAKE_DIALS_INDEXED", json.dumps(indexed))
    plan = run(tmp_path).document["summary"]["strategy"]
    assert plan["from_images"] == [2]


def test_a_cell_that_is_not_mxi_s_is_not_planned_from(programs, tmp_path):
    wrong = {f"indexed{k}.expt": [57.7, 57.7, 62.6] for k in ("0-1", "0", "1")}
    programs.setenv("FAKE_DIALS_CELL", json.dumps(wrong))
    done = run(tmp_path)
    summary = done.document["summary"]
    assert done.outcome == "succeeded" and summary["lattice"] and "strategy" not in summary
    assert "beam centre" in summary["strategy_missing"]


def test_the_lattice_stands_whatever_stops_the_strategy(programs, tmp_path):
    programs.setenv("FAKE_DIALS_STOP", "integrate")
    done = run(tmp_path)
    summary = done.document["summary"]
    assert done.outcome == "succeeded" and summary["lattice"]
    assert summary["strategy_missing"] == "DIALS stopped in integrate: integrate went wrong"


def test_rapd3_strategy_s_own_reason_is_kept(programs, tmp_path):
    programs.setenv("FAKE_STRATEGY_FAIL", "no resolution limit")
    summary = run(tmp_path).document["summary"]
    assert summary["strategy_missing"] == "rapd3-strategy: rapd3-strategy: no resolution limit"


@pytest.mark.parametrize(
    ("absent", "said"), [("rapd3-strategy", "rapd3-strategy is not"), ("dials.version", "DIALS is")]
)
def test_a_worker_without_the_programs_gives_the_lattice(programs, tmp_path, absent, said):
    (programs.folder / absent).unlink()
    done = run(tmp_path)
    summary = done.document["summary"]
    assert done.outcome == "succeeded" and summary["lattice"]
    assert said in summary["strategy_missing"]


def test_no_plan_without_the_exposure_or_when_not_wanted(programs, tmp_path):
    summary = run(tmp_path, exposure=None).document["summary"]
    assert "exposure and transmission were not sent" in summary["strategy_missing"]
    (tmp_path / "again").mkdir()
    summary = run(tmp_path / "again", strategy=False).document["summary"]
    assert "strategy" not in summary and "strategy_missing" not in summary


def test_a_snapshot_of_one_image_which_mxi_refuses_is_imported_by_dials(programs, tmp_path):
    done = run(tmp_path, omega=(86.0,), wedges=[{"start": 86.0, "width": 1.0, "images": 1}])
    assert done.outcome == "succeeded", done.problems
    summary = done.document["summary"]
    assert [i["omega"] for i in summary["images"]] == [86.0]
    assert summary["strategy"]["from_images"] == [1]


def test_a_snapshot_of_one_image_fails_as_before_without_dials(programs, tmp_path):
    (programs.folder / "dials.version").unlink()
    done = run(tmp_path, omega=(86.0,), wedges=[{"start": 86.0, "width": 1.0, "images": 1}])
    assert done.outcome == "failed"
    assert "needs DIALS, which is not installed" in json.dumps(done.document)


def test_cells_are_compared_as_lattices():
    cell = [57.70, 57.66, 149.80, 89.88, 89.96, 90.03]
    assert same_cell([149.8, 57.7, 57.7, 90, 90.1, 90], cell)  # another order of axes
    assert not same_cell([57.7, 57.7, 62.6, 90, 90, 90], cell)
    assert not same_cell([57.7, 57.7, 149.8, 90, 90, 95], cell)


def test_the_highest_recommended_setting_is_taken():
    found = {
        "9": {"bravais": "tP", "recommended": False},
        "8": {"bravais": "oC", "recommended": True},
        "10": {"bravais": "cP", "recommended": False},
        "1": {"bravais": "aP", "recommended": True},
    }
    assert best_setting(found)[0] == 8
    assert best_setting({"1": {"bravais": "aP", "recommended": False}})[0] == 1


def test_moving_the_beam_moves_only_the_detector_in_its_plane(tmp_path):
    panel = {"fast_axis": [1, 0, 0], "slow_axis": [0, -1, 0], "origin": [-150, 160, -200]}
    doc = {
        "beam": [{"direction": [0, 0, 1], "wavelength": 1.0}],
        "detector": [{"panels": [panel]}],
    }
    path = tmp_path / "x.expt"
    path.write_text(json.dumps(doc))
    move_beam(path, (151.0, 158.5))
    moved = read_experiment(json.loads(path.read_text()))
    assert moved["beam_centre"] == pytest.approx([151.0, 158.5])
    assert moved["distance"] == pytest.approx(200)
