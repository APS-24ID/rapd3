"""DIMPLE's log and files, read into a `fit-ligand/1` summary and its display blocks.

The figures come from `dimple.log`, section by section. Each blob DIMPLE's
find-blobs reports is measured here with gemmi: its peak in the mFo–DFc map in
σ, its volume from the grid points find-blobs counted, and the residues nearest
it in the refined model. Nothing here says whether a ligand is bound.
"""

import re
from pathlib import Path
from typing import Any

import gemmi
import numpy as np

from rapd3_pipelines.wrappers.dimple import DimpleRun

MAX_BLOBS = 10
PEAK_RADIUS = 2.0  # Å around a blob's centre in which its peak is looked for
NEAR_RADIUS = 6.0  # Å within which residues are named, nearest three
_CLUSTER = re.compile(r"^#(\d+)\s+(\d+) grid points, score\s+([\d.]+)", re.MULTILINE)
_GRID = re.compile(r"Nuvw = \(\s*(\d+),\s*(\d+),\s*(\d+)\)")
_REFMAC_VERSION = re.compile(r"Refmac version:\s*(\S+)")


def _refinements(run: DimpleRun) -> list[tuple[str, dict]]:
    """The restrained refinements, in order: jelly-body, then the final one."""
    return [
        (name, body)
        for name, body in run.log.items()
        if name.split()[0] in ("refmac5", "refmacat") and "free_r" in body
    ]


def placement(run: DimpleRun) -> tuple[str, str]:
    """rigid_body or molecular_replacement, and the program that placed the model."""
    for name in run.log:
        program = name.split()[0]
        if program in ("phaser", "molrep"):
            return "molecular_replacement", program
    return "rigid_body", "refmac5"


def refinement(run: DimpleRun) -> dict | None:
    steps = _refinements(run)
    if not steps:
        return None
    first, (last_name, last) = steps[0][1], steps[-1]
    bonds, angles = last.get("rmsBOND"), last.get("rmsANGL")
    version = None
    stdout = last.get("stdout")
    if stdout and (run.folder / stdout).exists():
        m = _REFMAC_VERSION.search((run.folder / stdout).read_text(errors="replace"))
        version = m.group(1) if m else None
    return {
        "r_work": {"before": first.get("ini_overall_r"), "after": last.get("overall_r")},
        "r_free": {"before": first.get("ini_free_r"), "after": last.get("free_r")},
        "rmsd_bonds": bonds[-1] if isinstance(bonds, list) and bonds else None,
        "rmsd_angles": angles[-1] if isinstance(angles, list) and angles else None,
        "d_high": (run.log.get("pointless") or {}).get("resol"),
        "cycles": sum(int(body.get("ncyc") or 0) for _, body in steps),
        "program": last_name.split()[0],
        "version": version,
    }


def blobs(run: DimpleRun) -> list[dict]:
    """Each blob find-blobs reported, largest score first, measured in the final map."""
    found = run.log.get("find-blobs") or {}
    centres, scores = found.get("blobs") or [], found.get("scores") or []
    if not centres or not run.map_coefficients.exists():
        return []
    points: dict[int, int] = {}
    grid_points = None
    stdout = found.get("stdout")
    if stdout and (run.folder / stdout).exists():
        text = (run.folder / stdout).read_text(errors="replace")
        points = {int(i): int(n) for i, n, _ in _CLUSTER.findall(text)}
        if m := _GRID.search(text):
            grid_points = int(m.group(1)) * int(m.group(2)) * int(m.group(3))
    mtz = gemmi.read_mtz_file(str(run.map_coefficients))
    grid = mtz.transform_f_phi_to_map("DELFWT", "PHDELWT", sample_rate=3)
    rms = float(np.std(np.array(grid, copy=False)))
    voxel = mtz.cell.volume / grid_points if grid_points else None
    model = _model(run)
    out = []
    for i, (xyz, score) in enumerate(zip(centres, scores, strict=False)):
        pos = gemmi.Position(*xyz)
        out.append(
            {
                "position": [round(float(v), 3) for v in xyz],
                "peak_sigma": round(_peak(grid, pos) / rms, 2) if rms else 0.0,
                "volume": round(points[i] * voxel, 1) if voxel and i in points else 0.0,
                "score": float(score),
                "nearest": _nearest(model, pos) if model else [],
            }
        )
    out.sort(key=lambda b: b["score"], reverse=True)
    return out[:MAX_BLOBS]


def _peak(grid: gemmi.FloatGrid, centre: gemmi.Position) -> float:
    """The highest value of the map within PEAK_RADIUS of a point."""
    step = 0.3
    n = int(PEAK_RADIUS / step)
    best = grid.interpolate_value(centre)
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            for k in range(-n, n + 1):
                d = (i * i + j * j + k * k) * step * step
                if d <= PEAK_RADIUS * PEAK_RADIUS:
                    p = gemmi.Position(
                        centre.x + i * step, centre.y + j * step, centre.z + k * step
                    )
                    best = max(best, grid.interpolate_value(p))
    return float(best)


def _model(run: DimpleRun) -> gemmi.Structure | None:
    try:
        st = gemmi.read_structure(str(run.model))
    except (RuntimeError, ValueError, OSError):
        return None
    st.setup_entities()
    return st


def _nearest(st: gemmi.Structure, pos: gemmi.Position) -> list[dict]:
    """The three residues nearest a point, symmetry mates included, waters left out."""
    model = st[0]
    ns = gemmi.NeighborSearch(model, st.cell, NEAR_RADIUS).populate()
    best: dict[tuple[str, str, str], float] = {}
    for mark in ns.find_atoms(pos, "\0", radius=NEAR_RADIUS):
        cra = mark.to_cra(model)
        if cra.residue.is_water():
            continue
        image = st.cell.find_nearest_pbc_image(pos, cra.atom.pos, mark.image_idx)
        distance = image.dist()
        seq = cra.residue.seqid
        key = (cra.chain.name, f"{seq.num}{seq.icode.strip()}", cra.residue.name)
        if distance < best.get(key, float("inf")):
            best[key] = distance
    ranked = sorted(best.items(), key=lambda kv: kv[1])[:3]
    return [
        {"chain": c, "number": n, "name": name, "distance": round(d, 2)}
        for (c, n, name), d in ranked
    ]


def fit_summary(
    run: DimpleRun, model_ref: dict, model_name: str, free_set: dict | None = None
) -> dict:
    where, program = placement(run)
    return {
        "model": {
            "sha256": model_ref["sha256"],
            "project_id": model_ref["project_id"],
            "file_name": model_name,
            "placement": where,
            "program": program,
        },
        "refinement": refinement(run),
        "free_set": free_set or {"kind": "fresh"},
        "blobs": blobs(run),
    }


def _free_set(free_set: dict) -> str:
    if free_set["kind"] == "fresh":
        return "the reduction's own, not matched to the model"
    text = f"{free_set['file_name']}, the project's reference"
    copied, extended = free_set.get("copied"), free_set.get("extended")
    if copied is not None and extended is not None and copied + extended:
        text += f" (copied for {copied / (copied + extended):.0%} of reflections"
        text += f", extended for {extended:,})" if extended else ")"
    if free_set.get("indexing") == "reindexed":
        text += f"; reindexed {free_set['reindexed']} to match the data"
    elif free_set.get("indexing") == "unchecked":
        text += "; its indexing could not be checked (no amplitudes)"
    return text


def blocks(summary: dict) -> list[dict]:
    """An overview, the blobs as a table, and the model in its map."""
    ref = summary.get("refinement")
    if not ref:
        return []

    def change(part: dict, fmt: str = "{:.3f}") -> str | None:
        before, after = part.get("before"), part.get("after")
        if after is None:
            return None
        return (
            f"{fmt.format(before)} → {fmt.format(after)}"
            if before is not None
            else fmt.format(after)
        )

    m = summary["model"]
    placed = "rigid body" if m["placement"] == "rigid_body" else "molecular replacement"
    items = [
        {"label": "Model", "value": m["file_name"], "unit": None},
        {"label": "Placed by", "value": f"{placed} ({m['program']})", "unit": None},
        {"label": "R", "value": change(ref["r_work"]), "unit": None},
        {"label": "R-free", "value": change(ref["r_free"]), "unit": None},
        {
            "label": "Free set",
            "value": _free_set(summary["free_set"]),
            "unit": None,
        },
        {"label": "Resolution", "value": _fmt(ref.get("d_high"), "{:.2f}"), "unit": "Å"},
        {"label": "RMSD bonds", "value": _fmt(ref.get("rmsd_bonds"), "{:.3f}"), "unit": "Å"},
        {"label": "RMSD angles", "value": _fmt(ref.get("rmsd_angles"), "{:.2f}"), "unit": "°"},
        {"label": "Refinement cycles", "value": ref.get("cycles"), "unit": None},
    ]
    out: list[dict[str, Any]] = [{"type": "keyvalue", "title": "DIMPLE", "items": items}]
    if summary.get("blobs"):
        out.append(
            {
                "type": "table",
                "title": "Unmodelled blobs",
                "columns": [
                    {"label": "Score", "unit": None},
                    {"label": "Peak", "unit": "σ"},
                    {"label": "Volume", "unit": "Å³"},
                    {"label": "Nearest", "unit": None},
                    {"label": "x, y, z", "unit": "Å"},
                ],
                "rows": [
                    [
                        b["score"],
                        b["peak_sigma"],
                        b["volume"],
                        ", ".join(
                            f"{r['name']} {r['chain']}{r['number']} ({r['distance']:.1f} Å)"
                            for r in b["nearest"]
                        )
                        or None,
                        " ".join(f"{v:.1f}" for v in b["position"]),
                    ]
                    for b in summary["blobs"]
                ],
            }
        )
    out.append({"type": "viewer3d", "title": "Model and maps"})
    return out


def _fmt(value: float | None, fmt: str) -> str | None:
    return None if value is None else fmt.format(value)


def write_log(workdir: Path, folder: Path) -> Path:
    """DIMPLE's printed output, its log and each program's log, as one UTF-8 file."""
    parts = []
    printed = workdir / "dimple.out"
    if printed.exists():
        parts.append(f"==== dimple\n{printed.read_text(errors='replace')}")
    if (folder / "dimple.log").exists():
        parts.append(f"==== dimple.log\n{(folder / 'dimple.log').read_text(errors='replace')}")
    for log in sorted(folder.glob("[0-9][0-9]-*.log")):
        parts.append(f"==== {log.name}\n{log.read_text(errors='replace')}")
    out = workdir / "dimple-run.log"
    out.write_text("\n".join(parts))
    return out
