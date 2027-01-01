"""A finished xia2 run as `reduce/1` (rapd3-result-summary.md section 3)."""

import re
from typing import Any

import gemmi

from rapd3_pipelines import plots
from rapd3_pipelines import reduction as r
from rapd3_pipelines.dials_reduce.summary import integration_plots
from rapd3_pipelines.wrappers import dials
from rapd3_pipelines.wrappers import xia2 as x
from rapd3_pipelines.wrappers.xia2 import Xia2Run

EDGE = 0.02  # Å: a limit this near what was integrated is the detector's edge


def reduce_summary(
    run: Xia2Run,
    *,
    cc_half_limit: float,
    d_min: float | None,
    images: tuple[int, int],
    seconds: float,
    pipeline: str,
) -> dict[str, Any]:
    scaler = x.read_scaler(run.json("xia2.json"))
    merging = run.json("LogFiles/*_merging-statistics.json")
    experiment = dials.read_experiment(run.json("DataFiles/*_scaled.expt"))
    shells = [r.shell(s) for s in dials.read_statistics(merging)[1]] if merging else []
    table = scaler["table"]
    statistics: dict[str, Any] = {
        "overall": dials.named(table, 0),
        "inner": dials.named(table, 1),
        "outer": dials.named(table, 2),
        "shells": shells,
    }
    # The shells share their edges, but the first has no lower one of its own.
    for s in shells:
        s.setdefault("d_res_low", statistics["overall"]["d_res_low"])
    model = experiment.get("error_model")
    if model and len(model) == 2:
        statistics["isa"] = r.isa(*model)
    d_high = statistics["overall"]["d_res_high"]
    limit, reached = scaler["limit"], scaler["integrated_to"]
    if d_min is not None:
        rule: dict[str, Any] = {"kind": "requested"}
    elif limit and not (reached and limit - reached < EDGE):
        rule = {"kind": "cc_half", "threshold": cc_half_limit}
    else:
        rule = {"kind": "detector_edge"}
    merged = gemmi.read_mtz_file(str(run.merged))
    cell = scaler["cell"] or list(merged.cell.parameters)
    su = scaler["cell_su"]
    processing: dict[str, Any] = {
        "images_used": {
            "first": images[0],
            "last": images[1],
            "count": images[1] - images[0] + 1,
        },
        "timing": {"xia2": seconds},
    }
    log = run.folder / "xia2.txt"
    text = log.read_text(errors="replace") if log.is_file() else ""
    indexing = sorted(run.folder.glob("LogFiles/*_INDEX.log"))
    if indexing:
        found = dials.fraction_indexed(indexing[-1].read_text(errors="replace"))
        if found is not None:
            processing["fraction_indexed"] = found
    if experiment.get("sigma_m"):
        processing["mosaicity"] = {
            "value": experiment["sigma_m"],
            "unit": "degrees",
            "definition": "dials.sigma_m",
        }
    if experiment.get("distance"):
        geometry: dict[str, Any] = {"distance": {"refined": experiment["distance"]}}
        given = re.search(r"^Distance ([\d.]+) =>", _read(run, "xia2-summary.dat"), re.M)
        if given:
            geometry["distance"]["header"] = float(given.group(1))
        if experiment.get("beam_centre"):
            geometry["beam_centre"] = {"refined": experiment["beam_centre"]}
        processing["geometry"] = geometry
    wilson = (table.get("Wilson B factor") or [None])[0]
    if wilson is not None:
        processing["wilson_b"] = wilson
    extras: dict[str, Any] = {"xia2.pipeline": pipeline}
    if x.dials_version(text):
        extras["xia2.dials_version"] = x.dials_version(text)
    if model and len(model) == 2:
        extras |= {"xia2.error_model_a": model[0], "xia2.error_model_b": model[1]}
    return {
        "statistics": statistics,
        "resolution": {
            "d_high": d_high,
            "rule": rule,
            "estimates": [
                {
                    "criterion": "cc_half",
                    "threshold": cc_half_limit,
                    "d": limit if rule["kind"] == "cc_half" else None,
                }
            ],
        },
        "cell_symmetry": {
            "cell": r.cell(cell, su if su and max(su[:3]) > 0 else None),
            "space_group": r.space_group(merged.spacegroup.hm),
            "alternatives": [
                {"space_group": r.space_group(symbol)}
                for symbol in scaler["likely"]
                if gemmi.SpaceGroup(symbol).number != merged.spacegroup.number
            ],
        },
        "processing": processing,
        "extras": extras,
    }


def _read(run: Xia2Run, name: str) -> str:
    path = run.folder / name
    return path.read_text(errors="replace") if path.is_file() else ""


VERDICTS = {
    "untwinned": "No twinning suspected",
    "twinned": "Twinning suspected",
    "strange": "Not the intensities of good, untwinned data, though this lattice has no twin law",
}


def blocks(run: Xia2Run) -> list[dict]:
    """What the summary does not hold: DIALS's figures image by image, where xia2 used it,
    and what Xtriage found of twinning and ice."""

    def xtriage() -> dict:
        logs = sorted(run.folder.glob("LogFiles/*[Xx]triage*.log"))
        return x.read_xtriage(logs[-1].read_text(errors="replace")) if logs else {}

    def twinning():
        found = xtriage()
        rows = [[name, *values] for name, values in found.get("statistics", {}).items()]
        if found.get("ice") is not None:
            rows.append(["Ice rings where the data look wrong", len(found["ice"]), None, None])
        columns = ["Test", "This crystal", "Untwinned", "Perfect twin"]
        return plots.table("Twinning and ice", columns, rows)

    def remarks():
        found = xtriage()
        said = []
        if verdict := VERDICTS.get(found.get("verdict")):
            figures = found["statistics"].get("⟨|L|⟩")
            by = (
                f": ⟨|L|⟩ is {figures[0]:.3f} ({figures[1]:g} untwinned, {figures[2]:g} a "
                "perfect twin)"
                if figures
                else ""
            )
            said.append(f"{verdict}, by the L-test{by}.")
        if rings := found.get("ice"):
            said.append(
                f"The data look wrong at ice rings: {', '.join(f'{d:g}' for d in rings)} Å."
            )
        return plots.noticing(said)

    logs = sorted(run.folder.glob("LogFiles/*_INTEGRATE.log"))
    return plots.gather(remarks, *(integration_plots(logs[-1]) if logs else []), twinning)
