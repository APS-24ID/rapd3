"""DIMPLE's log and files, read into a `fit-ligand/1` summary and its display blocks.

The figures come from `dimple.log`, section by section. Each blob DIMPLE's
find-blobs reports is measured here with gemmi: its peak in the mFo–DFc map in
σ, its volume from the grid points find-blobs counted, and the residues nearest
it in the refined model. Nothing here says whether a ligand is bound.
"""

import re
from pathlib import Path

import gemmi
import numpy as np

from rapd3_pipelines import plots
from rapd3_pipelines.density import nearest, peak, read_model
from rapd3_pipelines.wrappers.dimple import DimpleRun

MAX_BLOBS = 10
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
    model = read_model(run.model)
    out = []
    for i, (xyz, score) in enumerate(zip(centres, scores, strict=False)):
        pos = gemmi.Position(*xyz)
        out.append(
            {
                "position": [round(float(v), 3) for v in xyz],
                "peak_sigma": round(peak(grid, pos) / rms, 2) if rms else 0.0,
                "volume": round(points[i] * voxel, 1) if voxel and i in points else 0.0,
                "score": float(score),
                "nearest": nearest(model, pos) if model else [],
            }
        )
    out.sort(key=lambda b: b["score"], reverse=True)
    return out[:MAX_BLOBS]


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


REFINED = {"jelly": "jelly-body", "restr": "restrained"}


def by_cycle(run: DimpleRun) -> dict | None:
    """R and R-free over the cycles of all the refinements, on one axis. Each starts with
    the R of the model it was given, which for all but the first is the last one's."""
    r, r_free, parts = [], [], []
    for name, body in _refinements(run):
        cycles = list(
            zip(body.get("iter_overall_r") or [], body.get("iter_free_r") or [], strict=False)
        )
        if len(cycles) < 2:
            continue
        cycles = cycles[1:] if r else cycles
        r += [c[0] for c in cycles]
        r_free += [c[1] for c in cycles]
        kind = name.split()[1] if " " in name else name
        parts.append(f"{len(cycles) - (not parts)} {REFINED.get(kind, kind)}")
    if not r:
        return None
    n = list(range(len(r)))
    return plots.plot(
        "R and R-free by cycle",
        f"Cycle: {', then '.join(parts)}",
        "R",
        [
            {"name": "R", "x": n, "y": r, "mode": "lines+markers"},
            {"name": "R-free", "x": n, "y": r_free, "mode": "lines+markers"},
        ],
    )


def blocks(run: DimpleRun) -> list[dict]:
    """R by cycle, and the model in its maps. The final figures, the free set and the blobs
    are the summary's, drawn by the site's view of fit-ligand/1 for any pipeline, so are
    not repeated here."""
    return plots.gather(
        lambda: by_cycle(run), lambda: {"type": "viewer3d", "title": "Model and maps"}
    )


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
