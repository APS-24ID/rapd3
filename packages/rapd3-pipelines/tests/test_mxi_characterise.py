"""`mxi-characterise`: a snapshot's wedges, its lattice and the summary (ADR 0018)."""

import json
import os
import stat
import sys
from pathlib import Path

import gemmi
import h5py
import numpy as np
import pytest

from rapd3.contract.summaries import validate_summary
from rapd3.contract.verify import verify
from rapd3.runner.job import run_job
from rapd3.runner.pipeline import describe, find_pipeline
from rapd3_pipelines import diffraction
from rapd3_pipelines.mxi_characterise import MxiCharacterise, pictures
from rapd3_pipelines.mxi_characterise.lattice import lattices
from rapd3_pipelines.mxi_characterise.summary import blocks
from rapd3_pipelines.mxi_characterise.wedges import NoAngles, Wedge, experiment_list, from_master

DATA = Path(__file__).with_name("data")
PAIR = [{"start": 290.0, "width": 1.0, "images": 1}, {"start": 380.0, "width": 1.0, "images": 1}]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """The stand-in mxi for characterise first on the PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "mxi"
    script.write_text(
        f"#!{sys.executable}\nimport runpy, sys\n"
        f"sys.argv[0] = {str(DATA / 'fake_mxi_characterise.py')!r}\n"
        f"runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    for name in (
        "FAKE_SPOTS",
        "FAKE_INDEXED",
        "FAKE_CELL",
        "FAKE_INDEX_FAIL",
        "FAKE_ICE",
        "FAKE_MXI_CRASH",
    ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def snapshot_master(folder: Path, omega=(90.0, 91.0), dtype=np.uint32) -> Path:
    """A snapshot's master as the detector writes a pair: its images 1° apart."""
    folder.mkdir()
    n = len(omega)
    with h5py.File(folder / "x_sn1_000001.h5", "w") as f:
        f["data"] = np.zeros((n, 20, 20), dtype=dtype)
    path = folder / "x_sn1.nxs"
    with h5py.File(path, "w") as f:
        layout = h5py.VirtualLayout(shape=(n, 20, 20), dtype=dtype)
        layout[:] = h5py.VirtualSource("x_sn1_000001.h5", "data", shape=(n, 20, 20))
        f.create_group("entry/data").create_virtual_dataset("data", layout)
        f["entry/sample/transformations/omega"] = np.array(omega)
    return path


def _job(master, **settings):
    return {
        "job_id": "j1",
        "requester": {"kind": "rule", "id": "characterise-when-complete@1.0"},
        "settings": settings,
        "dataset": {"dataset_id": "d1", "master": str(master)},
    }


def _calls(work: Path) -> list[str]:
    return (work / "calls.txt").read_text().splitlines()


PICTURES = [("other", "png", "Image 1"), ("other", "png", "Image 2")]


def _images(done) -> list[dict]:
    return [b for b in done.document["blocks"] if b["type"] == "image"]


# Wedges


def test_a_two_image_master_is_read_as_a_pair_90_degrees_apart():
    assert from_master([90.0, 91.0]) == [
        Wedge(start=90.0, width=1.0, images=1),
        Wedge(start=180.0, width=1.0, images=1),
    ]
    assert from_master([0.0, 0.2, 0.4]) == [Wedge(start=0.0, width=0.2, images=3)]
    with pytest.raises(NoAngles, match="one image"):
        from_master([10.0])
    with pytest.raises(NoAngles, match="do not turn forward"):
        from_master([10.0, 10.0])


def test_each_wedge_gets_an_experiment_list_of_its_own_with_its_angles():
    imported = {
        "experiment": [{"identifier": "x", "imageset": 0, "scan": 0, "beam": 0}],
        "imageset": [{"template": "x.nxs", "single_file_indices": [0, 1, 2]}],
        "scan": [
            {
                "image_range": [1, 3],
                "properties": {
                    "epochs": [0.0, 0.1, 0.2],
                    "exposure_time": [0.1] * 3,
                    "oscillation": [0.0, 1.0, 2.0],
                },
            }
        ],
        "beam": [{"wavelength": 1.0}],
    }
    wedges = [Wedge(start=290, width=1, images=1), Wedge(start=10, width=0.5, images=2)]
    first = experiment_list(imported, wedges, 0, 1)
    assert first["scan"][0]["image_range"] == [1, 1]
    assert first["scan"][0]["properties"]["oscillation"] == [290.0, 291.0]  # width kept
    second = experiment_list(imported, wedges, 1, 1)
    assert second["scan"][0]["image_range"] == [2, 3]
    assert second["scan"][0]["properties"]["oscillation"] == [10.0, 10.5, 11.0]
    assert second["scan"][0]["properties"]["epochs"] == [0.1, 0.2]
    assert second["imageset"][0]["single_file_indices"] == [1, 2]
    assert second["experiment"][0]["identifier"] == "x-1" and second["beam"] == imported["beam"]
    assert imported["scan"][0]["image_range"] == [1, 3]  # not changed


# Lattices


def _primitive(cell, space_group):
    op = gemmi.SpaceGroup(space_group).centred_to_primitive()
    return gemmi.UnitCell(*cell).changed_basis_backward(op, False).parameters


@pytest.mark.parametrize(
    ("cell", "space_group", "expected", "conventional"),
    [
        ((57.70, 57.66, 149.80, 89.88, 89.96, 90.03), None, "tP", (57.68, 57.68, 149.8)),
        ((78, 78, 78, 90, 90, 90), "I 21 3", "cI", (78, 78, 78)),
        ((60, 80, 100, 90, 90, 90), "F 2 2 2", "oF", (80, 100, 60)),
        ((40, 90, 60, 90, 90, 90), "C 2 2 2", "oC", (40, 90, 60)),
        ((100, 50, 60, 90, 110, 90), "C 1 2 1", "mC", (100, 50, 60)),
        ((90, 90, 50, 90, 90, 120), "P 6", "hP", (90, 90, 50)),
        ((80, 80, 120, 90, 90, 120), "R 3:H", "hR", (80, 80, 120)),
        ((60, 60, 90, 90, 90, 90), "I 4", "tI", (60, 60, 90)),
        ((50, 40, 60, 90, 90, 90), "P 21 21 21", "oP", (40, 50, 60)),
        ((40, 50, 60, 90, 95, 90), "P 1 2 1", "mP", (40, 50, 60)),
        ((40, 50, 60, 80, 85, 95), "P 1", "aP", None),
    ],
)
def test_the_highest_lattice_a_cell_fits_in_its_conventional_setting(
    cell, space_group, expected, conventional
):
    given = cell if space_group is None else _primitive(cell, space_group)
    fits = lattices(given)
    assert fits[0].lattice == expected and fits[-1].lattice == "aP"
    if conventional:
        assert fits[0].cell[:3] == pytest.approx(conventional, abs=0.02)


def test_alternatives_are_every_lower_lattice_with_its_distortion():
    fits = lattices((57.70, 57.66, 149.80, 89.88, 89.96, 90.03))
    assert [f.lattice for f in fits] == ["tP", "oC", "oP", "mC", "mP", "aP"]
    assert fits[0].distortion == pytest.approx(0.13, abs=0.01) and fits[-1].distortion == 0
    cubic = [f.lattice for f in lattices(_primitive((78, 78, 78, 90, 90, 90), "I 21 3"))]
    assert cubic == ["cI", "hR", "tI", "oF", "oI", "mC", "aP"]
    assert [f.lattice for f in lattices((40, 50, 60, 89, 92, 90.5), max_obliquity=1)] == ["aP"]


# The pipeline, with the stand-in mxi


def test_pipeline_is_installed_and_described():
    assert find_pipeline("mxi-characterise") is MxiCharacterise
    d = describe(MxiCharacterise)
    assert d["programs"] == ["mxi"] and d["question"] == "characterise"
    assert d["settings"]["properties"]["max_cells"]["default"] == [150.0, 200.0, 300.0]


def test_a_pair_is_indexed_wedge_by_wedge_at_the_collection_s_angles(fake, tmp_path):
    fake.setenv("FAKE_SPOTS", "300,200")
    fake.setenv("FAKE_INDEXED", json.dumps({"indexed1.rflx": 0.4, "indexed1-150.rflx": 0.95}))
    fake.setenv("FAKE_ICE", json.dumps({"strong0.rflx": [3.669, 3.441]}))
    master, work = snapshot_master(tmp_path / "data"), tmp_path / "work"
    done = run_job(MxiCharacterise, _job(master, wedges=PAIR, exposure=0.05), work, gpu=True)
    assert done.outcome == "succeeded", done.problems
    calls = _calls(work)
    assert [c.split()[0] for c in calls] == ["import", "find", "find", "index", "index", "index"]
    assert "-o imported.expt" in calls[0] and "--image-range 1,2" in calls[0]
    assert all("--gpu" not in c for c in calls)  # 32-bit frames
    assert calls[3].startswith("index strong0.rflx") and "--max-cell" not in calls[3]
    assert "--max-cell 150" in calls[5] and "-o indexed1-150.rflx" in calls[5]  # then good
    wedge = json.loads((work / "wedge1.expt").read_text())
    assert wedge["scan"][0]["properties"]["oscillation"] == [380.0, 381.0]
    summary = done.document["summary"]
    validate_summary("characterise/1", summary)
    assert summary["angles_from"] == "signal"
    assert [(i["omega"], i["spots"], i["indexed"]) for i in summary["images"]] == [
        (290.0, 300, 297),
        (380.0, 200, 190),
    ]
    lattice = summary["lattice"]
    assert lattice["lattice"]["lattice"] == "tP" and lattice["from_images"] == [1]
    assert lattice["indexed_fraction"] == 0.99
    assert summary["resolution_estimate"] == {"d": 2.01, "method": "spot extent (mxi index)"}
    files = [(f["role"], f["format"], f.get("label")) for f in done.document["files"]]
    assert files == [("log", "text", None), *PICTURES]
    progress = [json.loads(x) for x in (work / "progress.jsonl").read_text().splitlines()]
    assert [p["after"] for p in progress] == ["find", "index"]
    noticed, one, two, plot = done.document["blocks"]
    assert (one["title"], two["title"]) == ("Image 1, 290°", "Image 2, 20°")
    # Of the second wedge, the indexing that did better, not the first one tried
    assert [(m["label"], len(m["points"])) for b in (one, two) for m in b["marks"]] == [
        *(("Indexed", 297), ("Not indexed", 3)),
        *(("Indexed", 190), ("Not indexed", 10)),
    ]
    assert one["marks"][0]["points"][0] == [0.5, 0.5]
    assert one["rings"][0]["centre"] == [0.55, 0.5]  # the beam as indexing refined it
    assert noticed["title"] == "Worth noticing"
    assert noticed["text"].splitlines() == [
        "Image 1 has spots crowding 3.67, 3.44 Å, where ice diffracts.",
        "Image 2 indexed only once cell edges up to 150 Å were allowed: 95% of the spots, "
        "and 40% before.",
    ]
    assert plot["title"] == "Spots by resolution"
    first, second = plot["figure"]["data"]
    assert (first["name"], second["name"]) == ("Image 1, 290°", "Image 2, 20°")
    assert first["y"] == [30] * 10 and first["x"][0] == pytest.approx(0.025)  # shells joined
    axis = plot["figure"]["layout"]["xaxis"]
    assert axis["range"] == [0, pytest.approx(0.5)]
    assert [float(d) for d in axis["ticktext"]] == pytest.approx(
        [x**-0.5 for x in axis["tickvals"]], abs=0.06
    )
    assert "strong1.log" in (work / "mxi.log").read_text()
    assert verify(done.document, storages={"work": work}).failed is False


def test_without_wedges_the_master_s_pair_is_taken_as_90_degrees_apart(fake, tmp_path):
    master, work = snapshot_master(tmp_path / "data"), tmp_path / "work"
    done = run_job(MxiCharacterise, _job(master), work)
    assert done.outcome == "succeeded", done.problems
    summary = done.document["summary"]
    assert summary["angles_from"] == "master"
    assert [i["omega"] for i in summary["images"]] == [90.0, 180.0]


def test_wedges_that_do_not_hold_the_dataset_s_images_fail(fake, tmp_path):
    master, work = snapshot_master(tmp_path / "data"), tmp_path / "work"
    done = run_job(MxiCharacterise, _job(master, wedges=PAIR[:1]), work)
    assert done.outcome == "failed"
    assert "the wedges hold 1 images, the dataset 2" in json.dumps(done.document)


def test_no_spots_is_no_diffraction_and_few_are_too_few(fake, tmp_path):
    master = snapshot_master(tmp_path / "data")
    fake.setenv("FAKE_SPOTS", "0")
    done = run_job(MxiCharacterise, _job(master, wedges=PAIR), tmp_path / "w1")
    assert done.outcome == "negative"
    summary = done.document["summary"]
    assert summary["negative"]["reason"] == "no_diffraction" and len(summary["images"]) == 2
    assert [b["label"] for b in _images(done)] == ["Image 1", "Image 2"]
    assert all("marks" not in b and b["rings"] for b in _images(done))
    assert len(done.document["files"]) == 3
    fake.setenv("FAKE_SPOTS", "5,12")
    done = run_job(MxiCharacterise, _job(master, wedges=PAIR), tmp_path / "w2")
    assert done.document["summary"]["negative"]["reason"] == "too_few_spots"
    marks = [b["marks"] for b in _images(done)]
    assert [(m["label"], len(m["points"])) for g in marks for m in g] == [
        ("Spots", 5),
        ("Spots", 12),
    ]
    assert "index" not in (tmp_path / "w2" / "calls.txt").read_text()


def test_a_lattice_that_indexes_too_few_of_its_spots_is_no_lattice(fake, tmp_path):
    master = snapshot_master(tmp_path / "data")
    fake.setenv(
        "FAKE_INDEXED",
        json.dumps(
            {f"indexed{k}{m}.rflx": 0.3 for k in (0, 1) for m in ("", "-150", "-200", "-300")}
        ),
    )
    done = run_job(MxiCharacterise, _job(master, wedges=PAIR), tmp_path / "w")
    assert done.outcome == "negative"
    summary = done.document["summary"]
    assert summary["negative"]["reason"] == "could_not_index"
    assert "indexed 30%" in summary["negative"]["message"]
    assert [i["indexed"] for i in summary["images"]] == [30, 30]
    first = _images(done)[0]
    assert [len(m["points"]) for m in first["marks"]] == [30, 70]  # as the summary counts them
    assert first["rings"][0]["centre"] == [0.5, 0.5]  # not from a lattice that was refused
    assert len([c for c in _calls(tmp_path / "w") if c.startswith("index")]) == 8


def test_mxi_finding_no_lattice_is_negative_and_a_crash_a_failure(fake, tmp_path):
    master = snapshot_master(tmp_path / "data")
    names = [f"indexed{k}{m}.rflx" for k in (0, 1) for m in ("", "-150", "-200", "-300")]
    fake.setenv("FAKE_INDEX_FAIL", ",".join(names))
    done = run_job(MxiCharacterise, _job(master, wedges=PAIR), tmp_path / "w1")
    assert done.document["summary"]["negative"]["reason"] == "could_not_index"
    assert "no lattice found" in done.document["summary"]["negative"]["message"]
    fake.delenv("FAKE_INDEX_FAIL")
    fake.setenv("FAKE_MXI_CRASH", "index")
    done = run_job(MxiCharacterise, _job(master, wedges=PAIR), tmp_path / "w2")
    assert done.outcome == "failed"


def test_pictures_can_be_left_out_and_their_failure_changes_nothing(fake, tmp_path, monkeypatch):
    master = snapshot_master(tmp_path / "data")
    done = run_job(MxiCharacterise, _job(master, wedges=PAIR, pictures=False), tmp_path / "w1")
    assert done.outcome == "succeeded" and _images(done) == []
    assert [f["role"] for f in done.document["files"]] == ["log"]

    def broken(*_):
        raise OSError("no such frame")

    monkeypatch.setattr(diffraction, "read_frame", broken)
    again = run_job(MxiCharacterise, _job(master, wedges=PAIR), tmp_path / "w2")
    assert again.outcome == "succeeded" and _images(again) == []
    assert again.document["summary"] == done.document["summary"]


def test_a_picture_of_very_many_spots_marks_the_strongest_and_says_so(fake, tmp_path):
    fake.setenv("FAKE_SPOTS", "6000,100")
    master = snapshot_master(tmp_path / "data")
    done = run_job(MxiCharacterise, _job(master, wedges=PAIR), tmp_path / "w")
    first, second = _images(done)
    assert sum(len(m["points"]) for m in first["marks"]) == 4000
    assert first["caption"] == "The 4000 strongest of its 6000 spots are marked."
    assert "caption" not in second


def test_no_picture_is_begun_once_the_others_took_too_long(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(pictures, "BUDGET_S", -1)
    done = run_job(
        MxiCharacterise, _job(snapshot_master(tmp_path / "data"), wedges=PAIR), tmp_path / "w"
    )
    assert done.outcome == "succeeded" and _images(done) == []


def test_a_known_cell_is_indexed_once_per_wedge(fake, tmp_path):
    master = snapshot_master(tmp_path / "data")
    fake.setenv("FAKE_INDEXED", json.dumps({"indexed0.rflx": 0.6, "indexed1.rflx": 0.6}))
    cell = [57.8, 57.8, 150.1, 90, 90, 90]
    done = run_job(
        MxiCharacterise, _job(master, wedges=PAIR, cell=cell, space_group="P41212"), tmp_path / "w"
    )
    assert done.outcome == "succeeded", done.problems
    index = [c for c in _calls(tmp_path / "w") if c.startswith("index")]
    assert len(index) == 2 and all("--unit-cell 57.8,57.8,150.1,90,90,90" in c for c in index)


def test_a_find_that_recorded_no_table_gives_no_blocks(tmp_path):
    with h5py.File(tmp_path / "strong0.rflx", "w") as f:
        f.create_group("reflections")
    wedge = Wedge(start=0, width=1, images=1)
    assert blocks([tmp_path / "strong0.rflx"], [wedge], [[1]], {}) == []
    assert blocks([tmp_path / "not-there.rflx"], [wedge], [[1]], {}) == []
