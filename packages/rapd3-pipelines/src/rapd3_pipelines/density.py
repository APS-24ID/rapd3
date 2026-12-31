"""Difference density measured the same way for every program that fits a model."""

from pathlib import Path

import gemmi

PEAK_RADIUS = 2.0  # Å around a blob's centre in which its peak is looked for
NEAR_RADIUS = 6.0  # Å within which residues are named, nearest three


def peak(grid: gemmi.FloatGrid, centre: gemmi.Position) -> float:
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


def read_model(path: Path) -> gemmi.Structure | None:
    try:
        st = gemmi.read_structure(str(path))
    except (RuntimeError, ValueError, OSError):
        return None
    st.setup_entities()
    return st


def nearest(st: gemmi.Structure, pos: gemmi.Position) -> list[dict]:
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
