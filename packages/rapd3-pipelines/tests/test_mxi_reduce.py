import json
from pathlib import Path

import numpy as np
import pytest

from rapd3.contract.blocks import validate_blocks
from rapd3.contract.summaries import validate_summary
from rapd3.contract.verify import verify
from rapd3.runner.job import run_job
from rapd3.runner.pipeline import describe, find_pipeline
from rapd3_pipelines import plots
from rapd3_pipelines.mxi_reduce import MxiReduce, frame_bits
from rapd3_pipelines.mxi_reduce import summary as s
from rapd3_pipelines.wrappers.mxi import parse_version, read_summary

RECORDED = Path(__file__).with_name("data") / "mxi-1.3.5-summary.h5"


@pytest.fixture(scope="module")
def steps():
    return read_summary(RECORDED)


def summarise(steps, **kw):
    options = {
        "rule": "cc_half",
        "cc_half_limit": 0.3,
        "d_min": None,
        "timing": {"find": 1.0},
        "pixel_mm": (0.075, 0.075),
    }
    options.update(kw)
    return s.reduce_summary(steps, **options)


# The wrapper


def test_version_is_read_from_mxis_first_line():
    assert parse_version("mxi 1.3.5") == "1.3.5"
    assert parse_version("mxi 1.10.0 (Metal)") == "1.10.0"
    assert parse_version("something else") is None


def test_summary_is_read_from_mxis_own_encoding(steps):
    assert [x["program"] for x in steps] == [
        "mxi_import",
        "mxi_find",
        "mxi_index",
        "mxi_refine",
        "mxi_integrate",
        "mxi_symmetry",
        "mxi_scale",
    ]
    scale = steps[-1]
    assert scale["merging_summary"]["shell"] == ["overall", "low", "high"]
    assert isinstance(scale["resolution_cc_half"], float)
    assert steps[0]["sweeps"]["file"] == ["x_master.h5"]
    json.dumps(steps)  # plain Python values only


# mxi's summary as reduce/1, from a recorded run


def test_isa_comes_from_the_error_model_and_is_left_out_without_one():
    from rapd3_pipelines.mxi_reduce.summary import isa

    assert isa(1.25, 0.2) == pytest.approx(4.0)  # I/sigma' tends to 1 / (a b)
    assert isa(None, 0.2) is None and isa(1.0, 0.0) is None


def test_recorded_run_maps_to_a_valid_reduce_summary(steps):
    summary = summarise(steps)
    validate_summary("reduce/1", summary)
    stats = summary["statistics"]
    assert stats["outer"]["d_res_high"] == pytest.approx(1.2593, abs=1e-4)
    assert stats["outer"]["cc_half"] == pytest.approx(0.318, abs=1e-3)
    assert stats["overall"]["percent_possible"] == pytest.approx(99.97, abs=0.01)
    assert len(stats["shells"]) == 20
    a = summary["extras"]["mxi.error_model_a"]
    b = summary["extras"]["mxi.error_model_b"]
    assert stats["isa"] == pytest.approx(1 / (a * b))
    highs = [x["d_res_high"] for x in stats["shells"]]
    assert highs == sorted(highs, reverse=True)
    cs = summary["cell_symmetry"]
    assert cs["space_group"] == {"number": 197, "symbol": "I 2 3"}
    assert cs["reindex"] == "b+c,a+c,a+b"
    assert cs["cell"]["a"]["value"] == pytest.approx(77.88, abs=0.01)
    assert cs["cell"]["a"]["su"] > 0 and cs["laue_confidence"] > 0.99
    assert [a["space_group"]["number"] for a in cs["alternatives"]] == [199]  # I 21 3
    p = summary["processing"]
    assert p["images_used"] == {"first": 1, "last": 3600, "count": 3600}
    assert p["fraction_indexed"] == pytest.approx(0.977, abs=1e-3)
    assert p["mosaicity"]["definition"] == "mxi.sigma_m"
    assert p["geometry"]["distance"]["header"] == 170.0
    assert p["geometry"]["beam_centre"]["refined"][0] == pytest.approx(159.09, abs=0.01)
    assert summary["extras"]["mxi.spots"] == 164173


def test_resolution_rule_follows_the_setting(steps):
    assert summarise(steps)["resolution"]["rule"] == {"kind": "cc_half", "threshold": 0.3}
    assert summarise(steps, rule="none")["resolution"]["rule"] == {
        "kind": "program_default",
        "program": "mxi",
    }
    assert summarise(steps, d_min=1.5)["resolution"]["rule"] == {"kind": "requested"}
    estimates = summarise(steps)["resolution"]["estimates"]
    assert estimates[0]["criterion"] == "cc_half" and estimates[0]["d"] == pytest.approx(
        1.259, abs=1e-3
    )


def test_a_cc_half_rule_that_did_not_cut_says_detector_edge(steps):
    changed = json.loads(json.dumps(steps))
    changed[-1]["resolution_cc_half"] = 0.9
    assert summarise(changed)["resolution"]["rule"] == {"kind": "detector_edge"}


def test_partial_summaries_after_each_step(steps):
    after_index = {k: v for k, v in summarise(steps[:3]).items() if v is not None}
    assert set(after_index) == {"processing", "extras"}
    validate_summary("reduce/1", after_index, partial=True)
    after_symmetry = summarise(steps[:6])
    assert after_symmetry["cell_symmetry"]["space_group"]["number"] == 197
    assert after_symmetry["statistics"] is None


def test_blocks_are_plots_by_image_not_the_summarys_statistics(steps):
    # The statistics by resolution are the summary's, drawn by the site's reduce/1 view.
    blocks = s.blocks(steps)
    validate_blocks(blocks)
    assert [b["title"] for b in blocks] == ["Spots by image", "Cell over the scan"]
    assert all(b["type"] == "plot" for b in blocks)
    spots = blocks[0]["figure"]["data"]
    assert len(spots) == 1 and "name" not in spots[0]  # one sweep: no legend
    assert 0 < len(spots[0]["x"]) <= plots.POINTS
    cell = blocks[1]["figure"]["data"]
    assert [t["name"].split()[0] for t in cell] == ["a", "b", "c"]
    assert all(abs(y) < 1 for t in cell for y in t["y"] if y is not None)  # per cent


def test_blocks_add_scale_and_i_over_sigma_by_image(steps):
    by_image = [{"image": [3.0, 8.0], "inverse_scale": [1.0, 0.9], "i_over_sigma": [2.0, 1.5]}]
    titles = [b["title"] for b in s.blocks(steps, by_image)]
    assert titles == ["Spots by image", "Scale by image", "I/σ(I) by image", "Cell over the scan"]


def test_values_image_by_image_are_binned_to_at_most_the_points():
    xs, ys = plots.binned([1, 3, 5, 7, None, 9, 2], first=1, points=3)
    assert xs == [2.0, 5.0, 7.0] and ys == [3.0, 8.0, 2.0]  # a None is left out of its bin
    assert plots.binned([4, 6], first=10, points=360) == ([10.0, 11.0], [4.0, 6.0])
    xs, ys = plots.binned(list(range(10)), first=1, points=5)
    assert xs == [1.5, 3.5, 5.5, 7.5, 9.5] and ys == [0.5, 2.5, 4.5, 6.5, 8.5]


def _scaled_rflx(path, z, inverse_scale, intensity, flags, image_range=(1, 10)):
    """A scaled .rflx as mxi lays one out, with only what read_by_image reads."""
    import h5py

    with h5py.File(path, "w") as f:
        experiments = f.create_group("experiments/experiment")
        experiments.attrs["__len__"] = 1
        experiments.create_group("0").attrs["scan"] = 0
        f.create_group("experiments/scan/0").attrs["image_range"] = np.array(image_range)
        r = f.create_group("reflections/0")
        n = len(z)
        r["id"] = np.zeros(n, dtype=np.int32)
        r["flags"] = np.array(flags, dtype=np.uint64)
        r["xyzobs.px.value"] = np.column_stack([np.zeros(n), np.zeros(n), z])
        r["inverse_scale_factor"] = np.array(inverse_scale, dtype=float)
        r["intensity.scale.value"] = np.array(intensity, dtype=float)
        r["intensity.scale.variance"] = np.full(n, 4.0)


def test_scaling_by_image_is_read_from_the_scaled_reflections(tmp_path):
    from rapd3_pipelines.wrappers.mxi import OUTLIER_IN_SCALING, SCALED, read_by_image

    path = tmp_path / "scaled.rflx"
    _scaled_rflx(
        path,
        z=[0.2, 0.7, 1.5, 9.9, 9.1],
        inverse_scale=[1.0, 3.0, 2.0, 0.5, 99.0],
        intensity=[2.0, 6.0, 8.0, 4.0, 1.0],
        flags=[SCALED, SCALED, SCALED, SCALED, SCALED | OUTLIER_IN_SCALING],
    )
    (sweep,) = read_by_image(path)
    assert sweep["image"] == [1.0, 2.0, 10.0]  # images 1, 2 and 10; the outlier left out
    assert sweep["inverse_scale"] == [2.0, 2.0, 0.5]
    assert sweep["i_over_sigma"] == [2.0, 4.0, 2.0]  # sigma 2
    assert sweep["reflections"] == [2, 1, 1]
    (binned,) = read_by_image(path, points=2)
    assert binned["image"] == [3.0, 8.0] and binned["reflections"] == [3, 1]


def test_a_file_with_no_reflections_gives_nothing_by_image(tmp_path):
    import h5py

    from rapd3_pipelines.wrappers.mxi import read_by_image

    with h5py.File(tmp_path / "x.rflx", "w") as f:
        f.create_group("summary")
    assert read_by_image(tmp_path / "x.rflx") == []


# The pipeline, with the stand-in mxi


def _job(master, **settings):
    return {
        "job_id": "j1",
        "requester": {"kind": "rule", "id": "standard"},
        "settings": settings,
        "dataset": {"dataset_id": "d1", "master": str(master)},
    }


def test_pipeline_is_installed_and_described():
    assert find_pipeline("mxi-reduce") is MxiReduce
    d = describe(MxiReduce)
    assert d["programs"] == ["mxi"] and d["question"] == "reduce"
    assert d["settings"]["properties"]["resolution_rule"]["default"] == "cc_half"


def test_pipeline_runs_every_step_and_makes_a_result(fake_mxi, master, tmp_path):
    work = tmp_path / "work"
    done = run_job(MxiReduce, _job(master), work, gpu=True, threads=4)
    assert done.outcome == "succeeded", done.problems
    calls = (work / "calls.txt").read_text().splitlines()
    assert [c.split()[0] for c in calls] == [
        "import",
        "find",
        "index",
        "refine",
        "integrate",
        "symmetry",
        "scale",
        "export",
        "merge",
    ]
    assert "--gpu" in calls[1] and "--gpu" in calls[4] and "-j 4" in calls[0]
    assert "--image-range 1,5" in calls[0]
    assert "--d-min-auto --cc-half-limit 0.3" in calls[6]
    assert "--d-min 1.25926" in calls[8] and "--free-fraction 0.05" in calls[8]
    doc = done.document
    assert [f["role"] for f in doc["files"]] == ["merged", "unmerged", "log"]
    assert set(doc["summary"]["processing"]["timing"]) >= {"find", "integrate", "merge"}
    programs = doc["provenance"]["execution"]["programs"]
    assert {p["version"] for p in programs} == {"1.3.5"} and len(programs) == 9
    progress = [json.loads(x) for x in (work / "progress.jsonl").read_text().splitlines()]
    assert [p["after"] for p in progress] == ["index", "integrate", "scale"]
    assert all(p["problem"] is None for p in progress)
    assert "==== mxi merge" in (work / "mxi.log").read_text()
    assert verify(doc, storages={"work": work}).failed is False


def test_settings_reach_mxi(fake_mxi, master, tmp_path):
    work = tmp_path / "w"
    done = run_job(
        MxiReduce,
        _job(
            master,
            d_min=1.5,
            space_group="I 2 3",
            cell=[77.9, 77.9, 77.9, 90, 90, 90],
            anomalous=True,
            gpu=False,
        ),
        work,
        gpu=True,
    )
    assert done.outcome == "succeeded", done.problems
    calls = (work / "calls.txt").read_text().splitlines()
    assert "--gpu" not in calls[1]
    assert "--unit-cell 77.9,77.9,77.9,90,90,90 --space-group I 2 3" in calls[2]
    assert "--d-min 1.5" in calls[6] and "--anomalous" in calls[6]
    assert done.document["summary"]["resolution"]["rule"] == {"kind": "requested"}


def test_a_step_that_says_no_is_a_negative_result(fake_mxi, master, tmp_path):
    fake_mxi.setenv("FAKE_MXI_FAIL", "index")
    done = run_job(MxiReduce, _job(master), tmp_path / "w")
    assert done.outcome == "negative", done.problems
    summary = done.document["summary"]
    assert summary["negative"] == {
        "reason": "could_not_index",
        "message": "mxi index: no lattice found in 12 spots",
    }
    assert summary["processing"]["images_used"]["count"] == 3600
    assert [f["role"] for f in done.document["files"]] == ["log"]


def test_images_mxi_cannot_read_are_a_failure_not_an_answer(fake_mxi, master, tmp_path):
    fake_mxi.setenv("FAKE_MXI_FAIL", "find")
    fake_mxi.setenv(
        "FAKE_MXI_MESSAGE",
        "none of the 5 images could be read, so nothing is written. The first error: "
        "the Metal signal calculation supports 16-bit data only",
    )
    done = run_job(MxiReduce, _job(master), tmp_path / "w")
    assert done.outcome == "failed", done.document
    assert done.document["step"] == "mxi find"
    assert "could be read" in done.document["reason"]


def test_32_bit_frames_are_found_and_integrated_without_the_gpu(fake_mxi, make_master, tmp_path):
    work = tmp_path / "w"
    done = run_job(MxiReduce, _job(make_master(tmp_path / "d", np.uint32)), work, gpu=True)
    assert done.outcome == "succeeded", done.problems
    calls = (work / "calls.txt").read_text().splitlines()
    assert not any("--gpu" in c for c in calls)


def test_16_bit_frames_go_to_the_gpu_though_the_master_says_32(fake_mxi, make_master, tmp_path):
    work = tmp_path / "w"
    master = make_master(tmp_path / "d", np.uint16, said=np.int32)
    done = run_job(MxiReduce, _job(master), work, gpu=True)
    assert done.outcome == "succeeded", done.problems
    calls = (work / "calls.txt").read_text().splitlines()
    assert [c.split()[0] for c in calls if "--gpu" in c] == ["find", "integrate"]


@pytest.mark.parametrize("said", [None, np.int32, np.uint16])
@pytest.mark.parametrize(("stored", "bits"), [(np.uint16, 16), (np.uint32, 32)])
def test_the_bits_are_those_of_the_stored_frames(make_master, tmp_path, stored, bits, said):
    assert frame_bits(make_master(tmp_path / "d", stored, said=said)) == bits


@pytest.mark.parametrize("said", [None, np.int32])
def test_the_bits_are_the_masters_word_when_the_frames_cannot_be_opened(
    make_master, tmp_path, said
):
    master = make_master(tmp_path / "d", np.uint16, said=said)
    (tmp_path / "d" / "x_000001.h5").unlink()
    assert frame_bits(master) == (32 if said else 16)


def test_no_spots_is_no_diffraction(fake_mxi, master, tmp_path):
    fake_mxi.setenv("FAKE_MXI_SPOTS", "0")
    done = run_job(MxiReduce, _job(master), tmp_path / "w")
    assert done.document["summary"]["negative"]["reason"] == "no_diffraction"


def _with(inner, overall=9.0) -> dict:
    return {"statistics": {"inner": {"cc_half": inner}, "overall": {"mean_i_over_sigma": overall}}}


@pytest.mark.parametrize(
    ("inner", "overall", "said"),
    [
        (0.946, 4.9, None),
        (0.3, 0.5, None),  # CC½ decides where there is one
        (0.29, 9.0, "CC½ is 0.29"),
        (-0.0044, -0.22, "CC½ is 0.00"),  # a real dataset with almost no diffraction
        (None, 1.0, None),
        (None, 0.4, "I/σ(I) is 0.4"),
        (None, None, None),
    ],
)
def test_data_with_no_signal_even_at_low_resolution_are_told_apart(inner, overall, said):
    message = s.no_signal(_with(inner, overall), 0.3)
    assert message is None if said is None else said in message


def test_the_recorded_run_has_signal_and_the_limit_is_the_settings(steps):
    summary = summarise(steps)
    assert s.no_signal(summary, 0.3) is None
    assert s.no_signal(summary, 0.9999) is not None


def test_scaled_data_with_no_signal_are_a_negative_result(fake_mxi, master, tmp_path):
    done = run_job(MxiReduce, _job(master, cc_half_limit=0.99999), tmp_path / "w")
    assert done.outcome == "negative", done.problems
    summary = done.document["summary"]
    assert summary["negative"]["reason"] == "no_signal"
    assert "lowest-resolution shell" in summary["negative"]["message"]
    assert summary["statistics"]["inner"]["cc_half"] is not None  # the figures that say so
    assert summary.get("resolution") is None
    assert [f["role"] for f in done.document["files"]] == ["log"]


def test_a_crash_is_a_failure_not_an_answer(fake_mxi, master, tmp_path):
    fake_mxi.setenv("FAKE_MXI_CRASH", "integrate")
    done = run_job(MxiReduce, _job(master), tmp_path / "w")
    assert done.outcome == "failed"
    assert done.document["step"] == "mxi integrate"


def test_an_old_mxi_is_refused(fake_mxi, master, tmp_path):
    fake_mxi.setenv("FAKE_MXI_VERSION", "1.2.0")
    done = run_job(MxiReduce, _job(master), tmp_path / "w")
    assert done.outcome == "failed"
    assert done.document["reason"] == "mxi 1.2.0 is older than 1.3.5"
