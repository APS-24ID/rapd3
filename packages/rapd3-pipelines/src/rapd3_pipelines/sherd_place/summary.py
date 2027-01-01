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
from rapd3_pipelines import plots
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


def _looks_like(site: dict) -> str | None:
    return LABELS.get(site.get("label"), site.get("label"))


def blobs(run: SherdRun) -> tuple[list[dict], list[str | None]]:
    """The sites with most electrons, largest first, measured in the final map; and what
    sherd says each looks like, in the same order."""
    found = sites(run)
    if not found:
        return [], []
    mtz = gemmi.read_mtz_file(str(run.map_coefficients))
    grid = mtz.transform_f_phi_to_map("DELFWT", "PHDELWT", sample_rate=3)
    rms = float(np.std(np.array(grid, copy=False)))
    model = read_model(run.model)
    out = []
    for site in found:
        # A site can be larger than the sphere searched for its peak: look about its own.
        top = site.get("peak") or site["centroid"]
        pos = gemmi.Position(*site["centroid"])
        blob = {
            "position": [round(float(v), 3) for v in site["centroid"]],
            "peak_sigma": round(peak(grid, gemmi.Position(*top)) / rms, 2) if rms else 0.0,
            "volume": _number(site.get("site_volume"), 1) or 0.0,
            "score": _number(site.get("site_electrons"), 1) or 0.0,
            "nearest": nearest(model, pos) if model else [],
        }
        out.append((blob, _looks_like(site)))
    out.sort(key=lambda pair: pair[0]["score"], reverse=True)
    return [blob for blob, _ in out[:MAX_BLOBS]], [label for _, label in out[:MAX_BLOBS]]


def fit_summary(run: SherdRun, model: InputFile, free_set: dict) -> dict:
    by_mr = bool(run.report.get("mr"))
    found, looks_like = blobs(run)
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
        "blobs": found,
        "extras": {
            "sherd.status": run.report.get("status"),
            "sherd.looks_like": looks_like,  # one for each blob
        },
    }


VERDICTS = {
    "ok": "trusts the model",
    "suspect": "does not trust the model",
    "bad_rfree": "R-free is too high to look for unmodelled density",
}


def blocks(run: SherdRun) -> list[dict]:
    """What the summary does not hold: sherd's doubts, how the model fits, and what sherd
    makes of each site."""
    report = run.report

    def doubts():
        said = list(report.get("warnings") or [])
        if report.get("status") == "bad_rfree":
            said.append("R-free is too high to look for unmodelled density.")
        return _words("sherd does not trust this model", said)

    def removed():
        names = (report.get("model") or {}).get("removed")
        said = [", ".join(map(str, names))] if names else []
        return _words("Taken out of the model before refinement", said)

    return plots.gather(
        doubts,
        lambda: _fit(report),
        lambda: _by_cycle(report),
        lambda: _site_table(run),
        removed,
        lambda: _words("sherd's notes", report.get("notes") or []),
        lambda: {"type": "viewer3d", "title": "Model and maps"},
    )


def _words(title: str, said: list) -> dict | None:
    return {"type": "text", "title": title, "text": _text(said)} if said else None


def _site_table(run: SherdRun) -> dict | None:
    """Every site, in sherd's order. Its heights are in units of the noise in the
    solvent, so they do not compare with the summary's."""
    columns = [
        ("Looks like", None),
        ("Why", None),
        ("Electrons", None),
        ("Height (Z)", None),
        ("Height without the model near it (Z)", None),
        ("x, y, z", "Å"),
        ("Anomalous (Z)", None),
        ("Volume", "Å³"),
        ("Nearest", None),
        ("Distance to it", "Å"),
    ]
    rows = [
        [
            _looks_like(site),
            site.get("reason"),
            _number(site.get("site_electrons"), 1),
            _number(site.get("z"), 1),
            _number(site.get("polder_z"), 1),
            ", ".join(f"{round(v, 1) + 0.0:.1f}" for v in site["centroid"]),
            _number(site.get("anomalous"), 1),
            _number(site.get("site_volume"), 1),
            site.get("near"),
            _number(site.get("distance"), 1),
        ]
        for site in sites(run)
    ]
    if not rows:
        return None
    return {
        "type": "table",
        "title": "What sherd makes of each site",
        "columns": [{"label": label, "unit": unit} for label, unit in columns],
        "rows": rows,
    }


def _by_cycle(report: dict) -> dict | None:
    """Servalcat's R as it refined: on the stronger reflections, so not the summary's."""
    final = (report.get("refinement") or {}).get("final") or {}
    values = [_number(v, 4) for v in final.get("r_work") or []]
    if len(values) < 2:
        return None
    trace = {"x": list(range(len(values))), "y": values, "mode": "lines+markers"}
    return plots.plot("R by cycle", "Cycle", "R on reflections above 2σ", [trace])


def _broken(geometry: dict) -> str | None:
    """The restraints left broken, by kind, and where the worst is."""
    counts = geometry.get("outliers")
    if not counts:
        return None
    said = [
        f"{n} {kind[:-1] if n == 1 and kind[-1] == 's' else kind}"
        for kind, n in counts.items()
        if n
    ]
    if not said:
        return "none"
    worst = next(iter(geometry.get("worst") or []), {})
    chain, _, rest = str(next(iter(worst.get("atoms") or []), "")).partition("/")
    residue = rest.split("/")[0].split()
    at = f"; the worst at {residue[0]} {chain}{residue[1]}" if len(residue) == 2 else ""
    return ", ".join(said) + at


def _fit(report: dict) -> dict:
    """sherd's verdict and what it is made from: each chain, the geometry, twinning."""
    refined = report.get("refinement") or {}
    quality = (report.get("data") or {}).get("quality") or {}
    items = [("sherd's verdict", VERDICTS.get(report.get("status"), report.get("status")), None)]
    for name, chain in (refined.get("chains") or {}).items():
        items += [
            (f"Chain {name}, correlation with its density", _number(chain.get("cc"), 2), None),
            (f"Chain {name}, mean B", _number(chain.get("b"), 1), "Å²"),
            (f"Chain {name}, residues", chain.get("residues"), None),
        ]
    geometry = (refined.get("final") or {}).get("geometry") or {}
    items.append(("Restraints broken", _broken(geometry), None))
    test = _number(quality.get("l_test"), 3)
    twinned = None
    if refined.get("twin"):
        twinned = "refined as a twin"
    elif quality.get("warning"):
        twinned = str(quality["warning"])
    elif test is not None:
        twinned = "not suspected"
    items.append(("Twinning", twinned, None))
    items.append(("⟨|L|⟩ (0.5 untwinned, 0.375 a perfect twin)", test, None))
    return {
        "type": "keyvalue",
        "title": "Does the model fit?",
        "items": [{"label": k, "value": v, "unit": u} for k, v, u in items if v is not None],
    }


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
