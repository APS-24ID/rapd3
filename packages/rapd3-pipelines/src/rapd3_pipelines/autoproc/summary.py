"""A finished autoPROC run as `reduce/1` (rapd3-result-summary.md section 3)."""

from pathlib import Path
from typing import Any

import gemmi

from rapd3_pipelines import plots
from rapd3_pipelines import reduction as r
from rapd3_pipelines.mxi_reduce import pixel_size_mm
from rapd3_pipelines.wrappers import autoproc as a
from rapd3_pipelines.wrappers import xds as x
from rapd3_pipelines.wrappers.autoproc import AutoprocRun


def partial(run: AutoprocRun) -> dict:
    """What a run that has not ended, or that stopped, has shown: the spots indexed."""
    path = run.latest("IDXREF.LP")
    found = x.spots_indexed(path.read_text(errors="replace")) if path else None
    if not found or not found[1]:
        return {}
    return {"processing": {"fraction_indexed": min(1.0, found[0] / found[1])}}


def _statistics(run: AutoprocRun, xml: dict, table: str) -> dict[str, Any]:
    path = run.find(table)
    shells, total = a.read_stats(path.read_text(errors="replace")) if path else ([], None)
    out: dict[str, Any] = {}
    for name in ("overall", "inner", "outer"):
        out[name] = dict(xml.get(name) or {})
    # The table has the completeness within the ellipsoid, which the XML may not.
    for name, row in (("overall", total), ("inner", shells[:1]), ("outer", shells[-1:])):
        row = row[0] if isinstance(row, list) and row else row or {}
        if not out[name]:
            out[name] = dict(row)
        elif out[name].get("percent_possible_ellipsoidal") is None:
            out[name]["percent_possible_ellipsoidal"] = row.get("percent_possible_ellipsoidal")
    return {k: r.shell(v) for k, v in out.items()} | {"shells": [r.shell(s) for s in shells]}


def reduce_summary(
    run: AutoprocRun,
    *,
    master: Path,
    images: tuple[int, int],
    requested: float | None,
    seconds: float,
) -> dict[str, Any]:
    xml = a.read_xml(run.find("autoPROC.xml"))
    merged = gemmi.read_mtz_file(str(run.find("truncate-unique.mtz")))
    statistics = _statistics(run, xml, "truncate-unique.stats")
    for key in ("percent_possible_ellipsoidal",):  # says nothing of an isotropic cut
        for shell in (statistics["overall"], statistics["inner"], statistics["outer"]):
            shell.pop(key, None)
        for shell in statistics["shells"]:
            shell.pop(key, None)
    extras: dict[str, Any] = {}
    unmerged = run.find("aimless_unmerged.mtz")
    if not statistics["shells"] and unmerged:
        statistics["shells"] = [r.shell(s) for s in a.shells_from_unmerged(unmerged)]
        extras["autoproc.shells_from"] = "the unmerged file, by gemmi"
    header = {}
    if path := run.latest("XDS_ASCII.HKL"):
        header = x.read_header(path)
        statistics["isa"] = header["isa"]
    d_high = statistics["overall"]["d_res_high"]
    at_limit = requested is not None and d_high <= requested + 0.02
    rule = {"kind": "requested"} if at_limit else {"kind": "program_default", "program": "autoPROC"}
    cell = xml.get("cell") or list(merged.cell.parameters)
    out: dict[str, Any] = {
        "statistics": statistics,
        "resolution": {"d_high": d_high, "rule": rule},
        "cell_symmetry": {
            "cell": r.cell(cell),
            "space_group": r.space_group(merged.spacegroup.hm),
        },
        "processing": _processing(run, xml, header, master, images, seconds),
        "anisotropic": _staraniso(run),
        "extras": extras,
    }
    return out


def _processing(run, xml: dict, header: dict, master: Path, images, seconds: float) -> dict:
    first, last = images
    out: dict[str, Any] = {
        "images_used": {"first": first, "last": last, "count": last - first + 1},
        "timing": {"autoproc": seconds},
        **partial(run).get("processing", {}),
    }
    if header.get("reflecting_range_esd"):
        out["mosaicity"] = {
            "value": header["reflecting_range_esd"],
            "unit": "degrees",
            "definition": "xds.reflecting_range_esd",
        }
    pixel = pixel_size_mm(master)
    if header.get("distance"):
        out["geometry"] = {"distance": {"refined": abs(header["distance"])}}
        centre = x.beam_centre(header | {"pixel": pixel}) if pixel else None
        if centre:
            refined = [(centre[i] - 0.5) * pixel[i] for i in (0, 1)]
            out["geometry"]["beam_centre"] = {"refined": refined}
    return out


def _staraniso(run: AutoprocRun) -> dict | None:
    """STARANISO's treatment, or None where it did not run."""
    if run.find("staraniso_alldata-unique.mtz") is None:
        return None
    path = run.find("autoPROC_staraniso.xml")
    xml = a.read_xml(path) if path else {}
    statistics = _statistics(run, xml, "staraniso_alldata-unique.stats")
    if not all(statistics[k].get("d_res_high") for k in ("overall", "inner", "outer")):
        return None
    return {
        "program": "STARANISO",
        "statistics": statistics,
        "resolution": {
            "d_high": statistics["overall"]["d_res_high"],
            "rule": {"kind": "program_default", "program": "STARANISO"},
            "anisotropic": xml.get("anisotropic"),
        },
    }


def blocks(printed: Path) -> list[dict]:
    """What the summary does not hold, from what autoPROC printed: how the symmetry was
    chosen, its spots, and its own warnings. The two treatments are the summary's."""

    def said() -> str:
        return printed.read_text(errors="replace")

    def spots():
        found = a.read_spots(said())
        items = [
            {"label": label, "value": found[key], "unit": None}
            for key, label in (
                ("found", "Found"),
                ("in_ice_ranges", "In ice-ring ranges"),
                ("ice_rings", "Active ice rings"),
            )
            if key in found
        ]
        if found.get("found") and "in_ice_ranges" in found:
            share = round(100 * found["in_ice_ranges"] / found["found"], 1)
            items.insert(2, {"label": "Share in ice-ring ranges", "value": share, "unit": "%"})
        return {"type": "keyvalue", "title": "Spots", "items": items} if items else None

    def remarks():
        lines = [
            f"This {name} ({here}) is newer than any this autoPROC was tested with"
            + (f" ({tested})." if tested else ".")
            for name, here, tested in a.read_untested(said())
        ]
        if n := a.read_spots(said()).get("ice_rings"):
            lines.append(f"autoPROC found {n} active ice ring{'' if n == 1 else 's'}.")
        return plots.noticing(lines)

    return plots.gather(
        remarks, lambda: r.symmetry_table(a.read_elements(said()), "r_meas", "Rmeas"), spots
    )
