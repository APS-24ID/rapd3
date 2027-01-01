"""Whether a model is what the crystal is, asked of the intensities, with no placement.

A crystal of a known form is packed as the entry was, so the model gives the data's
intensities where it lies in its own cell. They are compared at 10 to 3 Å, each divided
by its resolution shell's mean, as a correlation. A model of something else in the same
cell gives about zero (docs/research/rapd3-finding-known-structures.md, section 4).

The data may be indexed otherwise than the entry: by a symmetry of the lattice the
crystal has not, or in another setting. Every way to lay the entry's cell on the data's
lattice is tried.
"""

import itertools
from dataclasses import dataclass

import gemmi
import numpy as np

D_MAX, D_MIN = 10.0, 3.0
MOST = 20_000  # reflections compared: beyond this the resolution is cut
FEWEST = 100
SHELLS = 10
WITHIN, WITHIN_DEGREES = 0.07, 4.0  # of the cells, a little beyond any lookup's


@dataclass
class Data:
    """A dataset's merged intensities at the resolution compared."""

    cell: gemmi.UnitCell
    space_group: gemmi.SpaceGroup
    hkl: np.ndarray
    intensity: np.ndarray
    s2: np.ndarray

    @property
    def d_min(self) -> float:
        return float(1 / np.sqrt(self.s2.max()))


def read_data(path) -> Data:
    """The merged file's intensities, or the squares of its amplitudes. ValueError if it
    has neither."""
    mtz = gemmi.read_mtz_file(str(path))
    column, power = mtz.column_with_label("IMEAN"), 1
    if column is None:
        column = next((c for c in mtz.columns if c.type == "J"), None)
    if column is None:
        column, power = next((c for c in mtz.columns if c.type == "F"), None), 2
    if column is None:
        raise ValueError("the merged file has no intensities or amplitudes")
    values = np.array(column, dtype=float) ** power
    hkl = np.array(mtz.make_miller_array(), dtype=int)
    s2 = 1 / np.array(mtz.cell.calculate_d_array(hkl), dtype=float) ** 2
    use = np.isfinite(values) & (s2 >= 1 / D_MAX**2) & (s2 <= 1 / D_MIN**2)
    if use.sum() > MOST:
        use &= s2 <= np.sort(s2[use])[MOST - 1]
    return Data(mtz.cell, mtz.spacegroup, hkl[use], values[use], s2[use])


def _shells(s2: np.ndarray) -> np.ndarray:
    """The resolution shell of each reflection, the shells about equally full."""
    n = max(1, min(SHELLS, len(s2) // 50))
    edges = np.quantile(s2, np.linspace(0, 1, n + 1)[1:-1])
    return np.searchsorted(edges, s2, side="right")


def _normalised(values: np.ndarray, shell: np.ndarray) -> np.ndarray:
    means = np.bincount(shell, weights=values) / np.bincount(shell)
    return values / np.where(means > 0, means, 1.0)[shell]


def _angle(u: np.ndarray, v: np.ndarray) -> float:
    cosine = u @ v / (np.linalg.norm(u) * np.linalg.norm(v))
    return float(np.degrees(np.arccos(np.clip(cosine, -1, 1))))


def _centring(space_group: gemmi.SpaceGroup) -> np.ndarray:
    """The lattice points within a cell, as fractions of its edges."""
    return np.array(space_group.operations().cen_ops, dtype=float) / gemmi.Op.DEN


def indexings(data: Data, cell: gemmi.UnitCell, space_group: gemmi.SpaceGroup) -> list[np.ndarray]:
    """Each distinct way to index the data as an entry is, nearest cell first: a matrix M
    with (h k l) M the entry's index.

    Its columns are the entry's a, b and c as lattice vectors of the data. Two that a
    rotation of the entry's point group makes the same are one.
    """
    orth = np.array(data.cell.orth.mat.tolist())
    points = _centring(data.space_group)
    steps = np.array(list(itertools.product(range(-3, 4), repeat=3)), dtype=float)
    lattice = np.concatenate([steps + p for p in points])
    vectors = lattice @ orth.T
    lengths = np.linalg.norm(vectors, axis=1)
    edges, angles = cell.parameters[:3], cell.parameters[3:]
    near = [np.flatnonzero(np.abs(lengths / e - 1) <= WITHIN) for e in edges]
    volume = data.cell.volume / len(points) * len(_centring(space_group))
    rotations = [
        np.array(op.rot, dtype=float) / gemmi.Op.DEN for op in space_group.operations().sym_ops
    ]
    found = []
    for i, j in itertools.product(near[0], near[1]):
        if abs(_angle(vectors[i], vectors[j]) - angles[2]) > WITHIN_DEGREES:
            continue
        for k in near[2]:
            if (
                abs(_angle(vectors[j], vectors[k]) - angles[0]) > WITHIN_DEGREES
                or abs(_angle(vectors[i], vectors[k]) - angles[1]) > WITHIN_DEGREES
            ):
                continue
            m = np.column_stack([lattice[i], lattice[j], lattice[k]])
            # Right-handed, the same lattice, and the entry's centring points on it
            if not np.isclose(np.linalg.det(m) * data.cell.volume, volume, rtol=1e-3):
                continue
            if not all(_on(points, m @ p) for p in _centring(space_group)):
                continue
            off = sum(abs(lengths[n] / e - 1) for n, e in zip((i, j, k), edges, strict=True)) + sum(
                abs(a) for a in _off_angles(vectors, (i, j, k), angles)
            )
            found.append((round(off, 6), m))
    # The identity first among equals, so that data indexed as the entry is say so
    found.sort(key=lambda f: (f[0], not np.array_equal(f[1], np.eye(3))))
    out: list[np.ndarray] = []
    seen = set()
    for _, m in found:
        if m.tobytes() in seen:
            continue
        out.append(m)
        seen |= {(m @ r + 0.0).tobytes() for r in rotations}
    return out


def _off_angles(vectors, ijk, angles) -> list[float]:
    i, j, k = ijk
    pairs = ((j, k), (i, k), (i, j))
    return [
        (_angle(vectors[p], vectors[q]) - a) / 90 for (p, q), a in zip(pairs, angles, strict=True)
    ]


def _on(points: np.ndarray, p: np.ndarray) -> bool:
    off = points - p
    return bool(np.any(np.all(np.abs(off - np.round(off)) < 1e-6, axis=1)))


def reindexing(m: np.ndarray) -> str:
    """As crystallographers write it, e.g. -h,-l,-k."""
    said = []
    for column in m.T:
        text = ""
        for letter, n in zip("hkl", column, strict=True):
            if abs(n) < 1e-6:
                continue
            size = "" if abs(abs(n) - 1) < 1e-6 else f"{abs(n):g}"
            text += ("-" if n < 0 else "+" if text else "") + size + letter
        said.append(text)
    return ",".join(said)


def calculated(st: gemmi.Structure, d_min: float) -> np.ndarray:
    """|Fc|² of a structure where it lies, on a grid of every index to that resolution."""
    dc = gemmi.DensityCalculatorX()
    dc.d_min = d_min
    dc.set_grid_cell_and_spacegroup(st)
    dc.set_refmac_compatible_blur(st[0])  # its fall-off goes with the shells' means
    dc.put_model_density_on_grid(st[0])
    return np.abs(np.array(gemmi.transform_map_to_f_phi(dc.grid, half_l=False), copy=False)) ** 2


def compare(data: Data, st: gemmi.Structure) -> tuple[float, str] | None:
    """The best correlation of the data with a structure's intensities, and the indexing
    that gives it. None where the structure cannot be laid on the data's lattice, or too
    few reflections compare."""
    space_group = st.find_spacegroup()
    if space_group is None:
        return None
    ways = indexings(data, st.cell, space_group)
    if not ways or len(data.hkl) < FEWEST:
        return None
    # The entry's cell may be the smaller: a little further, so that every index is there
    grid = calculated(st, data.d_min * (1 - WITHIN))
    size, shell = np.array(grid.shape), _shells(data.s2)
    observed = _normalised(data.intensity, shell)
    best = None
    for m in ways:
        h = np.rint(data.hkl @ m).astype(int)
        inside = np.all(2 * np.abs(h) < size, axis=1)
        if inside.sum() < FEWEST:
            continue
        values = grid[tuple((h[inside] % size).T)].astype(float)
        if not np.all(np.isfinite(values)) or not values.std():
            continue
        fc = _normalised(values, shell[inside])
        cc = float(np.corrcoef(observed[inside], fc)[0, 1])
        if np.isfinite(cc) and (best is None or cc > best[0]):
            best = (cc, reindexing(m))
    return best
