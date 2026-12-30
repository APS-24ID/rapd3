"""The integrations run for comparison, with stand-ins for their programs: rapd-integrate
(XDS and CCP4), dials, xia2 and autoproc. Each answers `reduce` as the standard one does."""

import json
from pathlib import Path

import gemmi
import h5py
import pytest

from rapd3.contract.summaries import validate_summary
from rapd3.runner.job import run_job
from rapd3.worker.probe import capabilities, version_tuple
from rapd3_pipelines.autoproc import Autoproc
from rapd3_pipelines.dials_reduce import DialsReduce
from rapd3_pipelines.nxmx import as_dectris_writes, link_images, read_geometry
from rapd3_pipelines.rapd_integrate import RapdIntegrate
from rapd3_pipelines.wrappers import autoproc, dials, xds
from rapd3_pipelines.wrappers.autoproc import Process
from rapd3_pipelines.wrappers.autoproc import parse_version as autoproc_version
from rapd3_pipelines.xia2_reduce import Xia2Reduce

ALL = (RapdIntegrate, DialsReduce, Xia2Reduce, Autoproc)


def _run(pipeline, master, tmp_path, **settings):
    job = {
        "job_id": "6b1f80000000000000000003",
        "requester": {"kind": "rule", "id": "compare-integrations@1.0"},
        "settings": settings,
        "dataset": {"dataset_id": "ds", "master": str(master), "first": 1, "last": 5},
    }
    return run_job(pipeline, job, tmp_path / "work", threads=2)


def _files(done):
    return {(f["role"], f.get("label")): f for f in done.document["files"]}


def _reason(done):
    return done.document["summary"]["negative"]["reason"]


def _progress(tmp_path):
    return [json.loads(x) for x in (tmp_path / "work/progress.jsonl").read_text().splitlines()]


@pytest.mark.parametrize("pipeline", ALL)
def test_each_answers_reduce_with_its_files_and_versions(pipeline, tmp_path, nxmx, fake_reductions):
    done = _run(pipeline, nxmx, tmp_path)
    assert done.outcome == "succeeded", (done.problems, done.document)
    summary = done.document["summary"]
    validate_summary("reduce/1", summary)
    assert summary["cell_symmetry"]["space_group"]["symbol"] == "P 41 21 2"
    assert summary["statistics"]["isa"] if pipeline is not Autoproc else True
    assert len(summary["statistics"]["shells"]) >= 4
    lows = [s["d_res_low"] for s in summary["statistics"]["shells"]]
    assert lows == sorted(lows, reverse=True)
    assert 0.9 < summary["processing"]["fraction_indexed"] < 1
    assert {"merged", "unmerged", "log"} <= {role for role, _ in _files(done)}
    assert all(p["version"] for p in done.document["provenance"]["execution"]["programs"])


# rapd-integrate


def test_rapd_integrates_again_to_where_cc_half_is_significant(tmp_path, nxmx, fake_reductions):
    summary = _run(RapdIntegrate, nxmx, tmp_path).document["summary"]
    folder = tmp_path / "work/xds"
    first, second = (folder / f"XDS.{n}.INP" for n in (3, 4))
    assert "JOB= DEFPIX INTEGRATE CORRECT" in first.read_text()
    assert "INCLUDE_RESOLUTION_RANGE= 200 0.000" in first.read_text()
    assert "INCLUDE_RESOLUTION_RANGE= 200 1.500" in second.read_text()
    assert "refined geometry" in (folder / "INTEGRATE.4.LP").read_text()
    assert summary["resolution"]["d_high"] == 1.5
    assert summary["resolution"]["rule"] == {"kind": "program_default", "program": "XDS"}
    assert summary["statistics"]["isa"] == pytest.approx(20)
    # XDS's largest files are not kept
    assert not list(folder.glob("*.cbf")) and not (folder / "INTEGRATE.HKL").exists()
    assert [p["after"] for p in _progress(tmp_path)] == ["index", "integrate", "merge"]


def test_rapd_cuts_again_where_the_signal_ends_sooner(tmp_path, nxmx, fake_reductions):
    fake_reductions("soft")
    resolution = _run(RapdIntegrate, nxmx, tmp_path).document["summary"]["resolution"]
    assert resolution["d_high"] == 1.8
    assert resolution["rule"] == {"kind": "i_over_sigma", "threshold": 1.5}


def test_rapd_takes_a_requested_limit_and_symmetry(tmp_path, nxmx, fake_reductions):
    done = _run(RapdIntegrate, nxmx, tmp_path, d_min=2.0, space_group="P 41 21 2")
    summary = done.document["summary"]
    assert summary["resolution"]["rule"]["kind"] == "requested"
    assert summary["resolution"]["d_high"] == 2.0
    said = (tmp_path / "work/xds/XDS.INP").read_text()
    assert "SPACE_GROUP_NUMBER= 92" in said and "UNIT_CELL_CONSTANTS= 58 58 150" in said


def test_rapd_indexes_with_fewer_images_when_all_will_not(
    tmp_path, nxmx, fake_reductions, monkeypatch
):
    fake_reductions("half")
    job = {
        "job_id": "6b1f80000000000000000003",
        "requester": {"kind": "person", "id": "x"},
        "settings": {},
        "dataset": {"dataset_id": "ds", "master": str(nxmx), "first": 1, "last": 40},
    }
    done = run_job(RapdIntegrate, job, tmp_path / "work", threads=2)
    assert done.outcome == "succeeded", done.document
    assert "SPOT_RANGE= 1 20" in (tmp_path / "work/xds/XDS.3.INP").read_text()


def test_rapd_goes_on_where_few_spots_fit_or_the_spot_size_fails(tmp_path, nxmx, fake_reductions):
    for mode in ("poor", "size", "second"):
        fake_reductions(mode)
        (tmp_path / mode).mkdir()
        done = _run(RapdIntegrate, nxmx, tmp_path / mode)
        assert done.outcome == "succeeded", (mode, done.document)
    assert "HAS FAILED" in done.document["summary"]["extras"]["rapd.second_pass_failed"]


@pytest.mark.parametrize(
    ("mode", "outcome", "reason"),
    [
        ("blank", "negative", "no_diffraction"),
        ("few", "negative", "too_few_spots"),
        ("lattice", "negative", "could_not_index"),
        ("integrate", "negative", "could_not_integrate"),
        ("correct", "negative", "too_few_reflections"),
        ("weak", "negative", "no_signal"),
        ("noise", "negative", "no_signal"),
        ("unreadable", "failed", None),
        ("pointless", "failed", None),
    ],
)
def test_rapd_tells_the_crystals_answer_from_a_failure(
    mode, outcome, reason, tmp_path, nxmx, fake_reductions
):
    fake_reductions(mode)
    done = _run(RapdIntegrate, nxmx, tmp_path)
    assert done.outcome == outcome, done.document
    if reason:
        assert _reason(done) == reason
        assert ("log", None) in _files(done)


# DIALS


def test_dials_cuts_where_cc_half_falls_to_its_limit(tmp_path, nxmx, fake_reductions):
    summary = _run(DialsReduce, nxmx, tmp_path).document["summary"]
    assert summary["resolution"]["rule"] == {"kind": "cc_half", "threshold": 0.3}
    assert summary["resolution"]["d_high"] == 1.45
    symmetry = summary["cell_symmetry"]
    assert symmetry["laue_group"] == "P 4/m m m" and symmetry["laue_confidence"] == 0.97
    assert [a["space_group"]["number"] for a in symmetry["alternatives"]] == [96]
    assert summary["statistics"]["isa"] == pytest.approx(20)
    # Only the statistics with Friedel mates apart hold these
    assert summary["statistics"]["shells"][0]["anom_percent_possible"] == pytest.approx(99)
    assert summary["processing"]["wilson_b"] == 16.4
    assert summary["processing"]["geometry"]["distance"] == {"refined": 200.0, "header": 200.0}
    assert [p["after"] for p in _progress(tmp_path)] == ["index", "integrate"]
    # DIALS's largest files are not kept, but for the scaled one
    assert [p.name for p in (tmp_path / "work/dials").glob("*.refl")] == ["scaled.refl"]


def test_dials_says_where_the_detector_ended_first(tmp_path, nxmx, fake_reductions):
    fake_reductions("edge")
    resolution = _run(DialsReduce, nxmx, tmp_path).document["summary"]["resolution"]
    assert resolution["rule"]["kind"] == "detector_edge"
    assert resolution["estimates"][0]["d"] is None


def test_dials_takes_a_requested_limit_and_symmetry(tmp_path, nxmx, fake_reductions):
    done = _run(DialsReduce, nxmx, tmp_path, d_min=2.0, space_group="P 41 21 2")
    resolution = done.document["summary"]["resolution"]
    assert resolution["rule"]["kind"] == "requested" and resolution["d_high"] == 2.0
    # A known space group is not looked for again
    assert not (tmp_path / "work/dials.symmetry.out").exists()


@pytest.mark.parametrize(
    ("mode", "outcome", "reason"),
    [
        ("blank", "negative", "no_diffraction"),
        ("lattice", "negative", "could_not_index"),
        ("far", "negative", "could_not_index"),
        ("integrate", "negative", "could_not_integrate"),
        ("noise", "negative", "no_signal"),
        ("missing", "failed", None),
        ("crash", "failed", None),
    ],
)
def test_dials_tells_the_crystals_answer_from_a_failure(
    mode, outcome, reason, tmp_path, nxmx, fake_reductions
):
    fake_reductions(mode)
    done = _run(DialsReduce, nxmx, tmp_path)
    assert done.outcome == outcome, done.document
    if reason:
        assert _reason(done) == reason
        assert ("log", None) in _files(done)


def test_dialss_table_is_read_with_or_without_the_limit_it_suggests():
    suggested = """
                                            Suggested   Low    High  Overall
High resolution limit                           1.36    3.68    1.36    1.06
CC half                                       0.982   0.968   0.239*  0.982
Wilson B factor                              13.497
"""
    table = dials.read_table(suggested)
    assert table["High resolution limit"] == [1.06, 3.68, 1.36]
    assert table["CC half"] == [0.982, 0.968, 0.239]
    assert table["Wilson B factor"] == [13.497]


def test_dials_names_the_space_groups_it_cannot_tell_apart():
    said = "Using space group I 2 3, space group I 21 3 is equally likely.\n"
    assert "I 21 3" in dials.equally_likely(said)


# xia2


def test_xia2_gives_its_own_limit_and_rule(tmp_path, nxmx, fake_reductions):
    summary = _run(Xia2Reduce, nxmx, tmp_path).document["summary"]
    assert summary["resolution"]["rule"] == {"kind": "cc_half", "threshold": 0.3}
    assert summary["resolution"]["d_high"] == 1.45
    cell = summary["cell_symmetry"]["cell"]
    assert cell["a"] == {"value": 58.0, "su": 0.001} and cell["gamma"]["su"] is None
    assert [a["space_group"]["number"] for a in summary["cell_symmetry"]["alternatives"]] == [96]


@pytest.mark.parametrize(
    ("mode", "outcome", "reason"),
    [
        ("blank", "negative", "no_diffraction"),
        ("lattice", "negative", "could_not_index"),
        ("noise", "negative", "no_signal"),
        ("missing", "failed", None),
    ],
)
def test_xia2_tells_the_crystals_answer_from_a_failure(
    mode, outcome, reason, tmp_path, nxmx, fake_reductions
):
    fake_reductions(mode)
    done = _run(Xia2Reduce, nxmx, tmp_path)
    assert done.outcome == outcome, done.document
    assert not reason or _reason(done) == reason


# autoPROC


def test_autoproc_gives_both_treatments(tmp_path, nxmx, fake_reductions):
    done = _run(Autoproc, nxmx, tmp_path)
    summary = done.document["summary"]
    assert summary["resolution"]["d_high"] == 1.42
    assert summary["statistics"]["overall"]["percent_possible"] == 99.5
    assert "percent_possible_ellipsoidal" not in summary["statistics"]["overall"]
    other = summary["anisotropic"]
    assert other["program"] == "STARANISO" and other["resolution"]["d_high"] == 1.3
    overall = other["statistics"]["overall"]
    assert overall["percent_possible"] == 60.7
    assert overall["percent_possible_ellipsoidal"] == pytest.approx(92.09)
    assert len(other["statistics"]["shells"]) == 2
    files = _files(done)
    assert ("other", "STARANISO merged data") in files
    assert ("other", "autoPROC report") in files


def test_autoproc_without_staraniso_is_still_an_answer(tmp_path, nxmx, fake_reductions):
    fake_reductions("plain")
    done = _run(Autoproc, nxmx, tmp_path)
    assert done.outcome == "succeeded"
    assert done.document["summary"].get("anisotropic") is None


@pytest.mark.parametrize(
    ("mode", "outcome", "reason"),
    [
        ("blank", "negative", "no_diffraction"),
        ("lattice", "negative", "could_not_index"),
        ("noise", "negative", "no_signal"),
        ("broken", "failed", None),
        ("licence", "failed", None),
    ],
)
def test_autoproc_tells_the_crystals_answer_from_a_failure(
    mode, outcome, reason, tmp_path, nxmx, fake_reductions
):
    fake_reductions(mode)
    done = _run(Autoproc, nxmx, tmp_path)
    assert done.outcome == outcome, done.document
    assert not reason or _reason(done) == reason


def test_autoprocs_free_set_gets_the_name_rapd3_uses(tmp_path, fake_reductions):
    import runpy

    from rapd3_pipelines.autoproc import with_free_set

    fake = runpy.run_path(str(Path(__file__).with_name("data") / "fake_reductions.py"))
    fake["write_mtz"](tmp_path / "m.mtz", merged=True, free="FREE")
    renamed = gemmi.read_mtz_file(str(with_free_set(tmp_path / "m.mtz", tmp_path)))
    assert renamed.column_with_label("FreeR_flag").type == "I"


def test_fractions_in_autoprocs_xml_become_percentages():
    rows = [{"percent_possible": 0.995}, {"percent_possible": 1.0}]
    autoproc.as_percent(rows)
    assert [r["percent_possible"] for r in rows] == [99.5, 100.0]


# What a worker takes


def test_a_worker_says_why_it_cannot_take_them(monkeypatch, fake_reductions):
    names = [p.name for p in ALL]

    def cannot():
        return capabilities(names, gpu=False)[1]

    assert capabilities(names, gpu=False)[0] == names
    assert set(capabilities(names, gpu=False, named=False)[1]) == set(names)
    fake_reductions("other")
    assert "not autoPROC" in cannot()["autoproc"]
    fake_reductions("licence")
    assert "licence" in cannot()["autoproc"]
    fake_reductions("expired")
    assert "expired" in cannot()["rapd-integrate"]
    fake_reductions("")
    monkeypatch.setattr(xds, "PLUGINS", ("none.so",))
    assert "plug-in" in cannot()["rapd-integrate"]


# The geometry


def test_the_geometry_is_the_files_own(nxmx):
    g = read_geometry(nxmx)
    assert g.distance == pytest.approx(200) and g.origin == pytest.approx((2.5, 3.0))
    assert g.axis == (1.0, 0.0, 0.0) and g.beam == (0.0, 0.0, 1.0)
    assert (g.start, g.width, g.images) == pytest.approx((10, 0.2, 5))
    assert g.wavelength == pytest.approx(0.97918) and g.sensor == ("Si", pytest.approx(0.45))
    assert g.masked == [(1, 3, 0, 5)]


def test_the_images_are_reached_through_links(tmp_path, nxmx):
    for name in ("x_master.h5", "other_master.h5"):
        master = link_images(nxmx, tmp_path / name, name)
        assert master.name == name and master.resolve() == nxmx.resolve()
        with h5py.File(master) as f:
            assert f["entry/data/data_000001"].shape == (5, 4, 4)


@pytest.mark.parametrize(
    ("said", "version"),
    [
        ("autoPROC\n      Version:  1.0.5  <2024-01-23 02:46:51>\n", "1.0.5"),
        ("Global Phasing Limited\n      Version:  autoPROC 20260424\n", "20260424"),
        ("process: a tool for something else\nVersion: 3.2\n", None),
        ("autoPROC\nVersion: unknown\n", None),
    ],
)
def test_autoprocs_version_is_a_releases_number_or_a_snapshots_date(said, version):
    assert autoproc_version(said) == version
    if version:
        assert version_tuple(version) >= version_tuple(Process.minimum)


def test_autoproc_is_given_an_nxmx_master_as_dectris_writes_one(tmp_path, nxmx, fake_reductions):
    """It takes every length for metres, and finds angles and images only where DECTRIS's
    own files have them; the way the axis turns it cannot find at all."""
    before = nxmx.read_bytes()
    assert _run(Autoproc, nxmx, tmp_path).outcome == "succeeded"
    assert nxmx.read_bytes() == before
    said = (tmp_path / "work/autoproc/args.txt").read_text().splitlines()
    given = tmp_path / "work/images/x_master.h5"
    assert f"rapd,{given.parent},x_master.h5,1,5" in said
    assert "autoPROC_XdsKeyword_ROTATION_AXIS=1.000000 0.000000 0.000000" in said
    with h5py.File(given) as f, h5py.File(nxmx) as was:
        detector = f["entry/instrument/detector"]
        lengths = ("distance", "detector_distance", "x_pixel_size", "sensor_thickness")
        assert [detector[k][()] for k in lengths] == pytest.approx([0.2, 0.2, 7.5e-5, 4.5e-4])
        assert {detector[k].attrs["units"] for k in lengths} == {"m"}
        assert detector["detectorSpecific/nimages"][()] == 5
        turns = f["entry/sample/goniometer"]
        assert list(turns["omega"]) == pytest.approx([10, 10.2, 10.4, 10.6, 10.8])
        assert turns["omega_end"][4] == pytest.approx(11)
        assert list(f["entry/data"]) == ["data_000001"]
        assert (f["entry/data/data_000001"][()] == was["entry/data/data"][()]).all()
        assert detector["pixel_mask"].shape == (4, 4)


def _split(folder, *, gap=False) -> Path:
    """A master whose one virtual dataset is two files' images."""
    folder.mkdir()
    layout = h5py.VirtualLayout(shape=(5, 2, 2), dtype="u4")
    for name, first, last in (("a.h5", 0, 3), ("b.h5", 4 if gap else 3, 5)):
        with h5py.File(folder / name, "w") as f:
            f["data"] = [[[n] * 2] * 2 for n in range(first, last)]
            layout[first:last] = h5py.VirtualSource(f["data"])
    with h5py.File(folder / "m.nxs", "w", libver="latest") as f:
        f.create_group("entry/data").create_virtual_dataset("data", layout)
        f["entry/instrument/detector/x_pixel_size"] = 0.075
        f["entry/instrument/detector/x_pixel_size"].attrs["units"] = "mm"
        f.create_group("entry/sample")
    return folder / "m.nxs"


def test_a_virtual_dataset_becomes_the_files_it_is_made_of(tmp_path, nxmx):
    geometry = read_geometry(nxmx)
    out = as_dectris_writes(_split(tmp_path / "two"), tmp_path / "out", geometry)
    with h5py.File(out) as f:
        assert [f[f"entry/data/data_00000{n}"][:, 0, 0].tolist() for n in (1, 2)] == [
            [0, 1, 2],
            [3, 4],
        ]
        assert f["entry/instrument/detector/x_pixel_size"][()] == pytest.approx(7.5e-5)
    assert out.stat().st_size < 100_000


def test_a_master_is_left_alone_if_it_needs_nothing_or_images_are_missing(tmp_path, nxmx):
    geometry = read_geometry(nxmx)
    once = as_dectris_writes(nxmx, tmp_path / "once", geometry)
    assert as_dectris_writes(once, tmp_path / "again", geometry) is None
    assert as_dectris_writes(_split(tmp_path / "gap", gap=True), tmp_path / "o", geometry) is None
    assert not (tmp_path / "again").exists() and not (tmp_path / "o").exists()


@pytest.mark.parametrize(("most", "kept"), [(1000, True), (10, False)])
def test_autoprocs_page_is_kept_unless_it_is_huge(
    most, kept, tmp_path, nxmx, fake_reductions, monkeypatch
):
    monkeypatch.setattr("rapd3_pipelines.autoproc.MOST_REPORT", most)
    done = _run(Autoproc, nxmx, tmp_path)
    assert done.outcome == "succeeded"
    assert ("report" in {role for role, _ in _files(done)}) is kept
