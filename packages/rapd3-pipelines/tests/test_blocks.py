"""The display blocks read from what the programs of the integrations print: each parser on
samples trimmed from real runs (`data/printed`), and without the table it looks for."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import gemmi
import pytest

from rapd3.contract.blocks import BLOCKS_LIMIT, validate_blocks
from rapd3.runner.job import run_job
from rapd3_pipelines import plots
from rapd3_pipelines.autoproc import Autoproc
from rapd3_pipelines.dials_reduce import DialsReduce
from rapd3_pipelines.rapd_integrate import RapdIntegrate
from rapd3_pipelines.wrappers import autoproc, ccp4, dials, xds, xia2
from rapd3_pipelines.xia2_reduce import Xia2Reduce

PRINTED = Path(__file__).with_name("data") / "printed"


def _said(name):
    return (PRINTED / name).read_text()


def _run(pipeline, master, tmp_path):
    job = {
        "job_id": "6b1f80000000000000000003",
        "requester": {"kind": "person", "id": "x"},
        "settings": {},
        "dataset": {"dataset_id": "ds", "master": str(master), "first": 1, "last": 5},
    }
    done = run_job(pipeline, job, tmp_path / "work", threads=2)
    assert done.outcome == "succeeded", (done.problems, done.document)
    return done.document


# Whole runs, with the stand-ins

SYMMETRY = ["How the symmetry was chosen"]
TITLES = {
    RapdIntegrate: [
        "Worth noticing",
        "Scale by image",
        "Strong spots by image",
        "Mosaicity by image",
        "Rmerge by batch",
        "Twinning: the L-test",
        *SYMMETRY,
        "Screw axes",
    ],
    DialsReduce: [
        "Strong pixels by image",
        "I/σ(I) by image",
        "Profile fit by image",
        "Prediction error by image",
        *SYMMETRY,
        "Screw axes",
    ],
    Xia2Reduce: [
        "Worth noticing",
        "I/σ(I) by image",
        "Profile fit by image",
        "Prediction error by image",
        "Twinning and ice",
    ],
    Autoproc: ["Worth noticing", *SYMMETRY, "Spots"],
}


@pytest.mark.parametrize("pipeline", TITLES)
def test_each_integration_hands_over_its_blocks(pipeline, tmp_path, nxmx, fake_reductions):
    assert [b["title"] for b in _run(pipeline, nxmx, tmp_path)["blocks"]] == TITLES[pipeline]


@pytest.mark.parametrize("pipeline", TITLES)
def test_a_log_without_the_tables_gives_no_blocks_and_the_same_result(
    pipeline, tmp_path, nxmx, fake_reductions
):
    fake_reductions("bare")
    assert _run(pipeline, nxmx, tmp_path)["blocks"] == []


def test_autoprocs_beam_centre_is_along_the_detectors_own_axes(tmp_path, nxmx, fake_reductions):
    geometry = _run(Autoproc, nxmx, tmp_path)["summary"]["processing"]["geometry"]
    # Its CORRECT.LP gives the direct beam at 2094.20, 2242.01 px of 0.075 mm
    expected = [(v - 0.5) * 0.075 for v in (2094.20, 2242.01)]
    assert geometry["beam_centre"]["refined"] == pytest.approx(expected, abs=0.003)


def test_the_beam_centre_is_the_same_whichever_way_the_detectors_axes_point():
    header = {"origin": [2080.58, 2260.63], "distance": 270.263, "pixel": (0.075, 0.075)}
    turned = header | {
        "beam": [-0.003775, 0.005168, 0.999979],
        "x_axis": [-1.0, 0.0, 0.0],
        "y_axis": [0.0, -1.0, 0.0],
    }
    straight = header | {"beam": [0.003775, -0.005168, 0.999979]}
    assert xds.beam_centre(turned) == pytest.approx((2094.20, 2242.01), abs=0.03)
    assert xds.beam_centre(straight) == pytest.approx(xds.beam_centre(turned))
    # A detector seen from behind has its normal, and so its distance, the other way
    behind = straight | {"y_axis": [0.0, -1.0, 0.0], "distance": -270.263}
    assert xds.beam_centre(behind) == pytest.approx((2094.18, 2279.25), abs=0.03)


# What they are made with


def test_a_block_that_fails_or_is_refused_is_left_out_and_the_rest_kept():
    good = {"type": "text", "title": "x", "text": "y"}

    def breaks():
        raise KeyError("no such table")

    refused = {"type": "table", "title": "x", "columns": [{"label": "a"}], "rows": [[1, 2]]}
    no_number = refused | {"rows": [[float("nan")]]}
    makers = (breaks, lambda: refused, lambda: no_number, lambda: None, lambda: good)
    assert plots.gather(*makers) == [good]


def test_blocks_over_the_limit_together_lose_the_largest():
    def rows(n):
        return {"type": "table", "title": f"{n}", "columns": [{"label": "a"}], "rows": [[1]] * n}

    sizes = [BLOCKS_LIMIT // 8, 10, BLOCKS_LIMIT // 6]
    kept = plots.gather(*(lambda n=n: rows(n) for n in sizes))
    assert [b["title"] for b in kept] == [str(n) for n in sizes[:2]]
    validate_blocks(kept)


def test_an_image_without_a_figure_is_a_gap():
    block = plots.image_series("t", "y", {3: 1.0, 4: None, 6: 2.0})
    assert block["figure"]["data"][0]["x"] == [3.0, 6.0]
    assert plots.image_series("t", "y", {3: None}) is None
    assert plots.image_series("t", "y", {}) is None


# XDS and CCP4


def test_integrates_table_is_read_across_its_batches_of_images():
    found = xds.by_image(_said("INTEGRATE.LP"))
    assert list(found["SCALE"]) == [1, 2, 3, 26, 27, 28, 29]  # 30 has stars for a figure
    assert found["NSTRONG"][2] == 275 and found["SIGMAR"][26] == 0.12013
    assert found["SCALE"][29] is None  # an image it could not read
    assert xds.by_image(" INTEGRATE\n 1 0 1.0\n") == {}


def test_pointless_says_which_elements_and_screw_axes_it_saw():
    elements = ccp4.read_elements(PRINTED / "pointless.xml")
    assert [(e["element"], e["present"]) for e in elements] == [
        ("2-fold l", True),
        ("2-fold (1 −1 0)", True),
        ("4-fold l", False),
    ]
    assert (elements[0]["cc"], elements[0]["r_meas"]) == (0.79, 0.3)
    axes = ccp4.read_screw_axes(PRINTED / "pointless.xml")
    assert [(a["axis"], a["reflections"], a["probability"]) for a in axes] == [
        ("4₂ along c", 289, 0.009),
        ("4₁ along c", 289, 0.982),
        ("2₁ along a", 0, None),  # not measured, which is not unlikely
    ]


def test_aimless_gives_r_by_batch(tmp_path):
    batches = ccp4.read_batches(PRINTED / "aimless.xml")
    assert batches[0] == (3, 0.744) and len(batches) == 5  # and one without a figure
    (tmp_path / "x.xml").write_text("<AIMLESS/>")
    assert ccp4.read_batches(tmp_path / "x.xml") == []
    with pytest.raises(ET.ParseError):  # which `gather` takes for no block
        ccp4.read_batches(PRINTED / "INTEGRATE.LP")


def test_ctruncates_l_test():
    test = ccp4.read_l_test(_said("ctruncate.log"))
    assert test["mean"] == 0.515 and test["l"] == [0, 0.25, 0.5, 0.75, 1]
    assert (test["observed"][2], test["untwinned"][2], test["twin"][2]) == (0.4781, 0.5, 0.6875)
    assert ccp4.read_l_test("no such test") == {}


@pytest.mark.parametrize(("mean", "said"), [("0.515", "Not twinned"), ("0.408", "Perhaps twinned")])
def test_twinning_is_remarked_on_by_the_l_test(tmp_path, mean, said):
    from rapd3_pipelines.rapd_integrate.summary import blocks

    text = _said("ctruncate.log").replace("0.515", mean)
    (tmp_path / "ctruncate.log").write_text(text)
    first = blocks(tmp_path, tmp_path, was_cut=False)[0]
    assert first["text"].startswith(f"{said}, by the L-test: ⟨|L|⟩ is {mean}")


# DIALS and xia2


def test_dials_by_image():
    strong = dials.strong_by_image(_said("dials.find_spots.log"))
    assert strong[1] == 7448 and len(strong) == 5
    found = dials.integrated_by_image(_said("dials.integrate.log"))
    # The profile-fitted I/σ(I), not the summed; nothing by resolution; none with no spots
    assert found["i_over_sigma"] == {1: 11.19, 2: 13.85, 3: 14.24, 4: 14.57, 5: None}
    assert found["profile_cc"][2] == 0.44 and found["rmsd"][3] == 0.78
    assert not any(dials.integrated_by_image("nothing").values())


def test_dials_symmetry_and_screw_axes():
    elements = dials.read_elements(json.loads(_said("dials.symmetry.json")))
    assert [(e["element"], e["cc"], e["present"]) for e in elements] == [
        ("4-fold c", 0.85, True),
        ("2-fold a", 0.86, True),
        ("2-fold a−b", 0.21, False),
    ]
    # The least cell's axes a+b, b, c: its x is the input's x, and its y is y − x.
    said = {"cb_op_inp_min": ["a+b,b,c"]}
    assert dials._to_least(said) == gemmi.Op("x,-x+y,z")
    assert dials._to_least({"cb_op_inp_min": "x,-x+y,z"}) == gemmi.Op("x,-x+y,z")
    axes = dials.read_screw_axes(_said("dials.merge.log"))
    assert axes[0] == {"axis": "4₁ along c", "present": 5.657, "absent": 0.709, "score": 1.0}
    assert [a["axis"] for a in axes] == ["4₁ along c", "2₁ along a", "4₂ along c"]
    assert dials.read_screw_axes("No absences to check for this laue group\n") == []


@pytest.mark.parametrize(
    ("operator", "best", "named"),
    [
        ("y,x,-z", "a,b,c", (2, "a+b")),
        ("y,x,-z", "a+b,-a+b,c", (2, "a")),  # the same axis, in the C-centred cell
        ("z,x,y", "a,b,c", (3, "a+b+c")),
        ("x-y,x,z", "a,b,c", (6, "c")),
    ],
)
def test_an_elements_axis_is_named_in_the_cell_chosen(operator, best, named):
    assert dials._axis(gemmi.Op(operator), gemmi.Op(best), gemmi.Op("x,y,z")) == named


def test_xtriage_on_twinning_and_ice():
    said = _said("Xtriage.log")
    found = xia2.read_xtriage(said)
    assert found["statistics"]["⟨|L|⟩"] == [0.484, 0.5, 0.375]
    assert list(found["statistics"]) == ["⟨|L|⟩", "⟨L²⟩", "⟨I²⟩/⟨I⟩²", "⟨|E²−1|⟩"]
    assert found["verdict"] == "untwinned" and found["ice"] == []
    # As Xtriage words the others
    ice = said.replace(
        " No ice ring related problems detected.",
        " At 3.67 A there is a lower completeness than expected from the rest of the\n data set.\n"
        " At 2.25 A the z-score is more than 4.00 times the standard deviation of\n all z-scores",
    )
    assert xia2.read_xtriage(ice)["ice"] == [3.67, 2.25]
    odd = said.replace(
        "behave as\nexpected. No twinning is suspected.",
        "\nare significantly different than is expected from good to reasonable,\n"
        "untwinned data.\n",
    )
    assert xia2.read_xtriage(odd)["verdict"] == "twinned"
    none = odd + "As there are no twin laws possible given the crystal symmetry, there could be\n"
    assert xia2.read_xtriage(none)["verdict"] == "strange"
    assert xia2.read_xtriage("nothing") == {"statistics": {}, "verdict": None, "ice": None}


# autoPROC


def test_what_autoproc_prints():
    said = _said("autoproc.log")
    assert autoproc.read_spots(said) == {"found": 119193, "in_ice_ranges": 3706, "ice_rings": 0}
    elements = autoproc.read_elements(said)
    assert len(elements) == 6 and all(e["present"] for e in elements)
    assert elements[3] == {
        "element": "2-fold (1 −1 0)",
        "cc": 0.8,
        "r_meas": 0.286,
        "present": True,
    }
    assert autoproc.read_untested(said) == [
        ("XDS", "Apr 16, 2026", "Jan 19, 2025"),
        ("POINTLESS", "1.15.2", "1.14.2"),
    ]
    assert autoproc.read_spots("") == {}
    assert autoproc.read_elements("") == [] and autoproc.read_untested("") == []


def test_autoprocs_warnings_are_remarks(tmp_path):
    from rapd3_pipelines.autoproc.summary import blocks

    path = tmp_path / "autoproc.log"
    path.write_text(_said("autoproc.log").replace("range =  0", "range =  2", 1))
    assert blocks(path)[0]["text"].splitlines() == [
        "This XDS (Apr 16, 2026) is newer than any this autoPROC was tested with (Jan 19, 2025).",
        "This POINTLESS (1.15.2) is newer than any this autoPROC was tested with (1.14.2).",
        "autoPROC found 2 active ice rings.",
    ]
    assert blocks(tmp_path / "not-there.log") == []
