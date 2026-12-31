"""The cells of every crystal in the PDB, in a table the hub keeps (ADR 0028).

It is made from two public lists, each fetched whole, so that making it tells nobody
anything: the wwPDB's `crystal.idx`, with each entry's cell and space group, and RCSB's
clusters of sequences 95% alike, by which entries of one protein are told from others.
Looking a cell up in it asks nobody.
"""

import json
import os
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import gemmi
import numpy as np

CELLS_URL = "https://files.wwpdb.org/pub/pdb/derived_data/index/crystal.idx"
CLUSTERS_URL = "https://cdn.rcsb.org/resources/sequence/clusters/clusters-by-entity-95.txt"
NIGGLI_DEGREES = 3.0  # reduced cells' angles differ more than the cells they are from
FORMAT = 1
FEWEST = 100_000  # crystals in the PDB's list: with fewer it is not whole
# As the list writes some space groups, and gemmi does not
SPELLED = {"P 1-": "P -1", "P 21 21 2 A": "P 21 21 2", "A 1": "P 1"}


@dataclass(frozen=True)
class Match:
    """An entry whose cell and symmetry are the crystal's."""

    entry: str
    difference: float | None  # of the edge that differs most, as a fraction, if known
    group: str | None = None  # entries of the same molecules share one


def space_group_of(name: str, cell: list[float]) -> gemmi.SpaceGroup | None:
    """By its name, in the PDB's spelling too; the cell tells the two settings of R."""
    return gemmi.find_spacegroup_by_name(SPELLED.get(name, name), cell[3], cell[5])


def niggli(cell: Iterable[float], space_group: gemmi.SpaceGroup) -> list[float]:
    """The reduced cell, the same for every setting of one lattice."""
    vector = gemmi.GruberVector(gemmi.UnitCell(*cell), space_group.centring_type())
    vector.niggli_reduce()
    return list(vector.get_cell().parameters)


def symmetry(space_group: gemmi.SpaceGroup) -> tuple[str, str]:
    """What a lookup compares: the point group, and the lattice's centring. Screw axes are
    left out, which a reduction cannot always tell."""
    return space_group.point_group_hm(), space_group.centring_type()


def _codes(values: list[str]) -> tuple[np.ndarray, np.ndarray]:
    names, places = np.unique(np.array(values), return_inverse=True)
    return names, places.astype(np.int16)


class Table:
    """The table, in memory: about 211,000 crystals in 15 MB."""

    def __init__(self, date: str, made: str, arrays: dict[str, np.ndarray]):
        self.date, self.made = date, made
        self.arrays = arrays
        self.point_groups = {str(n): i for i, n in enumerate(arrays["point_groups"])}
        self.centrings = {str(n): i for i, n in enumerate(arrays["centrings"])}

    def __len__(self) -> int:
        return len(self.arrays["entries"])

    @property
    def age_days(self) -> float:
        return (datetime.now(UTC) - datetime.fromisoformat(self.made)).total_seconds() / 86400

    @classmethod
    def make(cls, cells: Path, clusters: Path, *, fewest: int | None = None) -> "Table":
        """The table from the two lists. ValueError if they are not what they should be."""
        entries, conventional, reduced, points, centrings = [], [], [], [], []
        groups: dict[tuple, gemmi.SpaceGroup | None] = {}
        lines = cells.read_text(errors="replace").splitlines()
        for line in lines:
            f = line.split(None, 8)
            if len(f) < 9 or f[1] != "CRYST1":
                continue
            try:
                cell = [float(v) for v in f[2:8]]
                key = (f[8][:11].strip(), cell[3], cell[5])
                if key not in groups:
                    groups[key] = space_group_of(key[0], cell)
                space_group = groups[key]
                # Structures not of crystals are given a cell of 1 Å
                if space_group is None or min(cell[:3]) < 2:
                    continue
                small = niggli(cell, space_group)
            except (ValueError, RuntimeError):
                continue
            entries.append(f[0].upper())
            conventional.append(cell)
            reduced.append(small)
            point, centring = symmetry(space_group)
            points.append(point)
            centrings.append(centring)
        if len(entries) < (FEWEST if fewest is None else fewest):
            raise ValueError(f"the PDB's list of cells holds only {len(entries)} crystals")
        date = lines[1].strip() if len(lines) > 1 else ""
        try:
            words = date.split()
            date = datetime.strptime(" ".join([*words[1:3], words[-1]]), "%b %d %Y").date()
            date = date.isoformat()
        except (ValueError, IndexError):
            date = datetime.now(UTC).date().isoformat()
        point_names, point_places = _codes(points)
        centring_names, centring_places = _codes(centrings)
        return cls(
            date,
            datetime.now(UTC).isoformat(timespec="seconds"),
            {
                "entries": np.array(entries),
                "cells": np.array(conventional, dtype=np.float32),
                "niggli": np.array(reduced, dtype=np.float32),
                "point_groups": point_names,
                "point_group": point_places,
                "centrings": centring_names,
                "centring": centring_places,
                "group": _grouped(entries, clusters),
            },
        )

    def save(self, path: Path) -> None:
        """Written beside and moved into place, so that a reader never meets half of it."""
        path.parent.mkdir(parents=True, exist_ok=True)
        said = json.dumps({"format": FORMAT, "date": self.date, "made": self.made})
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as part:
            np.savez_compressed(part, about=np.array(said), **self.arrays)
        os.replace(part.name, path)

    @classmethod
    def load(cls, path: Path) -> "Table":
        """ValueError if the file is no table of this kind."""
        try:
            with np.load(path, allow_pickle=False) as held:
                arrays = {k: held[k] for k in held.files}
            about = json.loads(str(arrays.pop("about")))
            if about["format"] != FORMAT:
                raise ValueError(f"its format is {about['format']}, not {FORMAT}")
            return cls(about["date"], about["made"], arrays)
        except (OSError, KeyError, ValueError, EOFError) as error:
            raise ValueError(f"{path}: not a table of cells: {error}") from None

    def look_up(
        self,
        cell: list[float],
        space_group: str,
        *,
        within: float = 0.05,
        within_degrees: float = 2.0,
    ) -> list[Match]:
        """The entries of the same point group and lattice whose cell is this one, in its
        own setting or in another, nearest first."""
        found = space_group_of(space_group, cell)
        if found is None:
            return []
        point, centring = symmetry(found)
        if point not in self.point_groups:
            return []
        a = self.arrays
        places = np.flatnonzero(a["point_group"] == self.point_groups[point])

        def off(ours: Iterable[float], theirs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            ours = np.array(ours, dtype=float)
            edges = np.abs(theirs[:, :3] / ours[:3] - 1).max(axis=1)
            return edges, np.abs(theirs[:, 3:] - ours[3:]).max(axis=1)

        edges, angles = off(cell, a["cells"][places])
        same = a["centring"][places] == self.centrings.get(centring, -1)
        plain = same & (edges <= within) & (angles <= within_degrees)
        small, small_angles = off(niggli(cell, found), a["niggli"][places])
        other = ~plain & (small <= within) & (small_angles <= NIGGLI_DEGREES)
        difference = np.where(plain, edges, small)
        distance = np.where(plain, edges + angles / 90, small + small_angles / 90)
        keep = np.flatnonzero(plain | other)
        order = keep[np.argsort(distance[keep], kind="stable")]
        return [
            Match(
                str(a["entries"][places[i]]),
                round(float(difference[i]), 4),
                f"{int(a['group'][places[i]]):x}",
            )
            for i in order
        ]


def _grouped(entries: list[str], clusters: Path) -> np.ndarray:
    """A number for each entry, the same for entries of the same molecules: its set of
    sequence clusters, so that a complex is no group of one of its parts."""
    known = set(entries)
    of = defaultdict(set)
    for n, line in enumerate(clusters.read_text(errors="replace").splitlines()):
        for name in line.split():
            entry = name.split("_")[0].upper()
            if entry in known:
                of[entry].add(n)
    if len(of) < len(entries) / 2:
        raise ValueError(f"RCSB's list of clusters names only {len(of)} of the crystals")
    numbers: dict = {}
    # An entry in no cluster, as one of nucleic acid is, is a group of its own
    return np.array(
        [numbers.setdefault(frozenset(of[e]) or e, len(numbers)) for e in entries], dtype=np.int32
    )


def choose(matches: list[Match], *, each: int, most: int) -> list[Match]:
    """The entries worth fetching: the nearest of every group before the second of any, and
    no more than `each` of one."""
    seen: Counter = Counter()
    ranked = []
    for place, match in enumerate(matches):
        key = match.group or match.entry
        if seen[key] < each:
            ranked.append((min(seen[key], 1), place, match))
            seen[key] += 1
    return [m for _, _, m in sorted(ranked, key=lambda r: r[:2])[:most]]
