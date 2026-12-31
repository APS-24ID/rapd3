"""sherd's report, read into a `fit-ligand/1` summary and its display blocks.

The figures come from `report.json`. R and R-free are those on amplitudes over all
reflections, as REFMAC's are, not Servalcat's own on the stronger ones. Each site's peak
and the residues nearest it are measured here as DIMPLE's blobs are, so the two lists
compare. A site's score is the electrons in its density. sherd's own order and labels,
which put what may be a ligand first, are a display block.
"""

import math
from pathlib import Path

import gemmi
import numpy as np

from rapd3.runner.pipeline import InputFile
from rapd3_pipelines.density import nearest, peak, read_model
from rapd3_pipelines.wrappers.sherd import SherdRun

MAX_BLOBS = 10
LABELS = {
    "ligand": "ligand-sized",
    "glycan": "sugar on Asn",
    "ion": "ion-like",
    "small": "small molecule or waters",
    "minor": "minor: water, ion or additive",
    "protein": "protein missing from the model",
    "model": "model error",
}


def _number(value, digits: int | None = None) -> float | None:
    """A finite number, or None: sherd writes NaN where it has none."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value) if digits is None else round(float(value), digits)


def refinement(run: SherdRun) -> dict | None:
    final = (run.report.get("refinement") or {}).get("final") or {}
    r_work, r_free = _number(final.get("r_f"), 4), _number(final.get("rfree_f"), 4)
    if r_work is None:
        return None
    geometry = final.get("geometry") or {}
    cycles = final.get("cycles")
    return {
        # Before refinement sherd has R only at low resolution, which would not compare.
        "r_work": {"before": None, "after": r_work},
        "r_free": {"before": None, "after": r_free},
        "rmsd_bonds": _number((geometry.get("bonds") or {}).get("rmsd")),
        "rmsd_angles": _number((geometry.get("angles") or {}).get("rmsd")),
        "d_high": _number((run.report.get("data") or {}).get("resolution")),
        "cycles": cycles if isinstance(cycles, int) else None,
        "program": "servalcat",
        "version": (run.report.get("programs") or {}).get("servalcat"),
    }


def sites(run: SherdRun) -> list[dict]:
    """sherd's sites in sherd's order, those with a place."""
    return [
        site
        for site in run.report.get("sites") or []
        if len(site.get("centroid") or []) == 3
        and all(_number(v) is not None for v in site["centroid"])
    ]


def blobs(run: SherdRun) -> list[dict]:
    """The sites with most electrons, largest first, measured in the final map."""
    found = sites(run)
    if not found:
        return []
    mtz = gemmi.read_mtz_file(str(run.map_coefficients))
    grid = mtz.transform_f_phi_to_map("DELFWT", "PHDELWT", sample_rate=3)
    rms = float(np.std(np.array(grid, copy=False)))
    model = read_model(run.model)
    out = []
    for site in found:
        # A site can be larger than the sphere searched for its peak: look about its own.
        top = site.get("peak") or site["centroid"]
        pos = gemmi.Position(*site["centroid"])
        out.append(
            {
                "position": [round(float(v), 3) for v in site["centroid"]],
                "peak_sigma": round(peak(grid, gemmi.Position(*top)) / rms, 2) if rms else 0.0,
                "volume": _number(site.get("site_volume"), 1) or 0.0,
                "score": _number(site.get("site_electrons"), 1) or 0.0,
                "nearest": nearest(model, pos) if model else [],
            }
        )
    out.sort(key=lambda b: b["score"], reverse=True)
    return out[:MAX_BLOBS]


def fit_summary(run: SherdRun, model: InputFile, free_set: dict) -> dict:
    by_mr = bool(run.report.get("mr"))
    return {
        "model": {
            "sha256": model.ref["sha256"],
            **model.source,
            "file_name": model.name,
            "placement": "molecular_replacement" if by_mr else "rigid_body",
            "program": "phaser" if by_mr else "sherd",
        },
        "refinement": refinement(run),
        "free_set": free_set,
        "blobs": blobs(run),
        "extras": {"sherd.status": run.report.get("status")},
    }


def blocks(run: SherdRun, summary: dict) -> list[dict]:
    """What the summary does not hold: sherd's doubts, and what it makes of each site."""
    out = []
    report = run.report
    doubts = list(report.get("warnings") or [])
    if report.get("status") == "bad_rfree":
        doubts.append("R-free is too high to look for unmodelled density.")
    if doubts:
        out.append(
            {"type": "text", "title": "sherd does not trust this model", "text": _text(doubts)}
        )
    if found := sites(run)[:MAX_BLOBS]:
        out.append(
            {
                "type": "table",
                "title": "What sherd makes of each site",
                "columns": [
                    {"label": "Looks like"},
                    {"label": "Why"},
                    {"label": "Electrons"},
                    {"label": "Height (Z)"},
                    {"label": "Height without the model near it (Z)"},
                    {"label": "x, y, z", "unit": "Å"},
                ],
                "rows": [
                    [
                        LABELS.get(site.get("label"), site.get("label")),
                        site.get("reason"),
                        _number(site.get("site_electrons"), 1),
                        _number(site.get("z"), 1),
                        _number(site.get("polder_z"), 1),
                        ", ".join(f"{v:.1f}" for v in site["centroid"]),
                    ]
                    for site in found
                ],
            }
        )
    if removed := (report.get("model") or {}).get("removed"):
        out.append(
            {
                "type": "text",
                "title": "Taken out of the model before refinement",
                "text": _text([", ".join(map(str, removed))]),
            }
        )
    if notes := report.get("notes"):
        out.append({"type": "text", "title": "sherd's notes", "text": _text(notes)})
    out.append({"type": "viewer3d", "title": "Model and maps"})
    return out


def _text(lines: list) -> str:
    return "\n".join(map(str, lines))[:4000]


def write_log(workdir: Path, folder: Path) -> Path:
    """What sherd printed, its report and each program's log, as one UTF-8 file."""
    parts = []
    for name, path in (("sherd", workdir / "sherd.out"), ("report.json", folder / "report.json")):
        if path.exists():
            parts.append(f"==== {name}\n{path.read_text(errors='replace')}")
    for log in sorted(folder.rglob("*.log")):
        parts.append(f"==== {log.relative_to(folder)}\n{log.read_text(errors='replace')}")
    out = workdir / "sherd-run.log"
    out.write_text("\n".join(parts))
    return out
