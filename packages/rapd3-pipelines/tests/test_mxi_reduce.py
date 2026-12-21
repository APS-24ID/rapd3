import json
from pathlib import Path

import numpy as np
import pytest

from rapd3.contract.blocks import validate_blocks
from rapd3.contract.summaries import validate_summary
from rapd3.contract.verify import verify
from rapd3.runner.job import run_job
from rapd3.runner.pipeline import describe, find_pipeline
from rapd3_pipelines.mxi_reduce import MxiReduce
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


def test_blocks_are_valid(steps):
    blocks = s.blocks(summarise(steps))
    assert [b["type"] for b in blocks] == ["keyvalue", "table", "plot"]
    validate_blocks(blocks)
    assert blocks[0]["items"][0] == {"label": "Space group", "value": "I 2 3", "unit": None}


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


def test_no_spots_is_no_diffraction(fake_mxi, master, tmp_path):
    fake_mxi.setenv("FAKE_MXI_SPOTS", "0")
    done = run_job(MxiReduce, _job(master), tmp_path / "w")
    assert done.document["summary"]["negative"]["reason"] == "no_diffraction"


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
