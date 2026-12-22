"""The Bravais lattices a P1 cell fits, from its metric symmetry (Le Page 1982).

A snapshot gives a cell but too few reflections to judge the symmetry of the
intensities, so what it can say is which lattices the cell's shape allows. The cell
is Niggli-reduced; gemmi finds the rotations that keep its metric to within an
obliquity (the angle between a would-be two-fold axis and its lattice plane's
normal); every subgroup of them that is a lattice's holohedry is a lattice the cell
fits, built in its conventional setting with the cell averaged to that lattice's
constraints. Its distortion is the largest obliquity among its two-fold axes.
"""

import itertools
from dataclasses import dataclass

import gemmi
import numpy as np

# The obliquity up to which a rotation counts as a symmetry of the lattice (degrees).
MAX_OBLIQUITY = 3.0

# Highest symmetry first, for the order alternatives are listed in.
ORDER = ("cF", "cI", "cP", "hP", "hR", "tI", "tP", "oF", "oI", "oC", "oP", "mC", "mP", "aP")


@dataclass(frozen=True)
class Fit:
    lattice: str  # e.g. tP
    cell: tuple[float, float, float, float, float, float]  # conventional, constrained
    distortion: float  # degrees


def reduced(cell: tuple[float, ...]) -> gemmi.UnitCell:
    gv = gemmi.GruberVector(gemmi.UnitCell(*cell), "P", True)
    gv.niggli_reduce()
    return gv.get_cell()


def lattices(cell: tuple[float, ...], max_obliquity: float = MAX_OBLIQUITY) -> list[Fit]:
    """Every lattice the cell fits, highest symmetry first, aP last."""
    r = reduced(cell)
    metric = _metric(r)
    rotations = [_rot(op) for op in gemmi.find_lattice_symmetry(r, "P", max_obliquity).sym_ops]
    obliquity = {_key(_rot(op)): o for op, o in gemmi.find_lattice_2fold_ops(r, max_obliquity)}
    best: dict[str, Fit] = {}
    for group in _subgroups(rotations):
        kind = _system(group)
        if kind is None:
            continue
        built = _conventional(kind, group, metric)
        if built is None:
            continue
        lattice, basis = built
        twofolds = [obliquity.get(_key(g), 0.0) for g in group if _order(g) == 2]
        fit = Fit(lattice, _constrained(lattice, basis, metric), max(twofolds, default=0.0))
        if lattice not in best or fit.distortion < best[lattice].distortion:
            best[lattice] = fit
    return [best[name] for name in ORDER if name in best]


# Rotations, as integer matrices acting on fractional coordinates of the reduced cell.


def _rot(op: gemmi.Op) -> np.ndarray:
    return np.array(op.rot, dtype=int) // gemmi.Op.DEN


def _key(m: np.ndarray) -> tuple[int, ...]:
    return tuple(int(v) for v in m.ravel())


def _order(m: np.ndarray) -> int:
    k, p = 1, m.copy()
    while not np.array_equal(p, np.eye(3, dtype=int)):
        p, k = p @ m, k + 1
        if k > 6:
            raise ValueError("not a crystallographic rotation")
    return k


def _closure(generators: list[np.ndarray]) -> list[np.ndarray]:
    found = {_key(np.eye(3, dtype=int)): np.eye(3, dtype=int)}
    frontier = list(generators)
    while frontier:
        g = frontier.pop()
        if _key(g) in found:
            continue
        found[_key(g)] = g
        frontier += [g @ h for h in found.values()] + [h @ g for h in found.values()]
    return list(found.values())


def _subgroups(rotations: list[np.ndarray]) -> list[list[np.ndarray]]:
    """Every subgroup a pair of the rotations generates (each lattice holohedry's
    rotation group needs at most two generators), each once."""
    seen, out = set(), []
    for a, b in itertools.combinations_with_replacement(rotations, 2):
        group = _closure([a, b])
        key = frozenset(_key(g) for g in group)
        if key not in seen:
            seen.add(key)
            out.append(group)
    return out


def _system(group: list[np.ndarray]) -> str | None:
    """The holohedry whose rotations these are, or None: counted by the rotations'
    orders (2, 3, 4 and 6 fold), as each holohedry has its own count."""
    counts = {n: sum(1 for g in group if _order(g) == n) for n in (2, 3, 4, 6)}
    return {
        (0, 0, 0, 0): "a",
        (1, 0, 0, 0): "m",
        (3, 0, 0, 0): "o",
        (5, 0, 2, 0): "t",
        (3, 2, 0, 0): "hR",
        (7, 2, 0, 2): "hP",
        (9, 8, 6, 0): "c",
    }.get((counts[2], counts[3], counts[4], counts[6]))


# The conventional setting.


def _metric(cell: gemmi.UnitCell) -> np.ndarray:
    m = np.array(cell.orth.mat.tolist())
    return m.T @ m


def _axis(rotation: np.ndarray) -> np.ndarray:
    """The shortest lattice vector along a rotation's axis."""
    for v in _vectors():
        if np.array_equal(rotation @ v, v):
            return v
    raise ValueError("no axis found")


_VECTORS: list[np.ndarray] = []


def _vectors(n: int = 3) -> list[np.ndarray]:
    """Lattice vectors with indices up to n, shortest index sum first, one of each ±."""
    if not _VECTORS:
        found = []
        for v in itertools.product(range(-n, n + 1), repeat=3):
            if any(v) and next(x for x in v if x) > 0:
                found.append(np.array(v))
        found.sort(key=lambda v: (np.abs(v).sum(), tuple(-abs(x) for x in v)))
        _VECTORS.extend(found)
    return _VECTORS


def _length(v: np.ndarray, metric: np.ndarray) -> float:
    return float(np.sqrt(v @ metric @ v))


def _shortest(candidates, metric: np.ndarray) -> np.ndarray:
    return min(candidates, key=lambda v: _length(v, metric))


def _perpendicular(rotation: np.ndarray) -> list[np.ndarray]:
    """Lattice vectors perpendicular to a rotation's axis, as the symmetry has it
    (not by the measured, slightly bent metric): those its turns sum to nothing."""
    turns, p = [], np.eye(3, dtype=int)
    for _ in range(_order(rotation)):
        turns.append(p)
        p = p @ rotation
    total = sum(turns)
    return [v for v in _vectors() if not (total @ v).any()]


def _conventional(kind: str, group: list[np.ndarray], metric: np.ndarray):
    """The lattice's name and its conventional basis (rows, in reduced-cell
    coordinates), or None when no setting is found within the indices searched."""
    by_order = {n: [g for g in group if _order(g) == n] for n in (2, 3, 4, 6)}
    if kind == "a":
        return "aP", np.eye(3, dtype=int)
    if kind == "m":
        b = _axis(by_order[2][0])
        plane = sorted(_perpendicular(by_order[2][0]), key=lambda v: _length(v, metric))
        for a, c in itertools.combinations(plane, 2):
            basis = np.array([a, b, c])
            det = abs(round(np.linalg.det(basis)))
            if det in (1, 2):
                if det == 2 and _centring(basis) not in ("C", "A"):
                    continue  # an I or B setting: a shorter C one follows
                if det == 2 and _centring(basis) == "A":
                    basis = np.array([c, -b, a])
                return ("mP" if det == 1 else "mC"), _right_handed(basis)
        return None
    if kind == "o":
        axes = [_axis(g) for g in by_order[2]]
        basis = _right_handed(np.array(axes))
        return _centred("o", basis)
    if kind == "c":
        axes = [_axis(g) for g in by_order[4]]
        unique = _distinct_axes(axes)
        return _centred("c", _right_handed(np.array(unique)))
    if kind == "t":
        c = _axis(by_order[4][0])
        four = by_order[4][0]
        options = []
        for g in by_order[2]:
            a = _axis(g)
            if np.array_equal(a, c) or np.array_equal(a, -c):
                continue
            basis = _right_handed(np.array([a, four @ a, c]))
            options.append(basis)
        built = [_centred("t", b) for b in options]
        built = [b for b in built if b is not None]
        return min(built, key=lambda nb: abs(round(np.linalg.det(nb[1])))) if built else None
    if kind in ("hP", "hR"):
        turn = by_order[6][0] if kind == "hP" else by_order[3][0]
        c = _axis(turn)
        a = _shortest(_perpendicular(turn), metric)
        # b at 120° to a: a turned by 120° about c (a sixfold turned twice).
        third = turn @ turn if kind == "hP" else turn
        b = third @ a
        basis = np.array([a, b, c])
        if np.linalg.det(basis) < 0:
            basis = np.array([b, a, c])
        det = abs(round(np.linalg.det(basis)))
        if kind == "hP" and det == 1:
            return "hP", basis
        if kind == "hR" and det == 3:
            return "hR", basis
        return None
    return None


def _distinct_axes(axes: list[np.ndarray]) -> list[np.ndarray]:
    out: list[np.ndarray] = []
    for v in axes:
        if not any(np.array_equal(v, u) or np.array_equal(v, -u) for u in out):
            out.append(v)
    return out


def _right_handed(basis: np.ndarray) -> np.ndarray:
    return basis if np.linalg.det(basis) > 0 else np.array([basis[0], basis[1], -basis[2]])


def _centring(basis: np.ndarray) -> str:
    """The centring of a conventional basis of determinant 2 or 4: where the reduced
    cell's own vectors fall in it."""
    inverse = np.linalg.inv(basis.T.astype(float))
    points = {tuple(np.round((inverse @ e) % 1, 3) % 1) for e in np.eye(3)}
    halves = {
        (0.0, 0.5, 0.5): "A",
        (0.5, 0.0, 0.5): "B",
        (0.5, 0.5, 0.0): "C",
        (0.5, 0.5, 0.5): "I",
    }
    found = {halves[p] for p in points if p in halves}
    if {"A", "B", "C"} <= found or len(found) >= 2 and "I" not in found:
        return "F"
    return found.pop() if len(found) == 1 else "?"


def _centred(system: str, basis: np.ndarray):
    det = abs(round(np.linalg.det(basis)))
    if det == 1:
        return f"{system}P", basis
    centring = _centring(basis)
    if det == 4 and centring == "F" and system in ("o", "c"):
        return f"{system}F", basis
    if det == 2 and centring == "I" and system in ("o", "t", "c"):
        return f"{system}I", basis
    if det == 2 and system == "o" and centring in ("A", "B", "C"):
        # Turn the centred face to ab, keeping the axes right-handed.
        a, b, c = basis
        turned = {"A": (b, c, a), "B": (c, a, b), "C": (a, b, c)}[centring]
        return "oC", np.array(turned)
    return None


def _constrained(lattice: str, basis: np.ndarray, metric: np.ndarray):
    """The conventional cell, averaged to the lattice's constraints."""
    g = basis @ metric @ basis.T
    a, b, c = (float(np.sqrt(g[i, i])) for i in range(3))

    def angle(i, j):
        return float(np.degrees(np.arccos(g[i, j] / np.sqrt(g[i, i] * g[j, j]))))

    al, be, ga = angle(1, 2), angle(0, 2), angle(0, 1)
    system = lattice[0]
    if system == "c":
        a = b = c = (a + b + c) / 3
        al = be = ga = 90.0
    elif system == "h":
        a = b = (a + b) / 2
        al, be, ga = 90.0, 90.0, 120.0
    elif system == "t":
        a = b = (a + b) / 2
        al = be = ga = 90.0
    elif system == "o":
        al = be = ga = 90.0
        if lattice == "oP":
            a, b, c = sorted((a, b, c))
    elif system == "m":
        al = ga = 90.0
    return tuple(round(x, 3) for x in (a, b, c, al, be, ga))
