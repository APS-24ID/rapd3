"""A project's reference free set, made ready for DIMPLE (plan decision 31).

The reference is usually the reflection file the project's model was refined
against: an MTZ, or structure factors in mmCIF as the PDB keeps them. Its free-R
flags are rewritten in CCP4's convention, the test set 0 and the working set
spread over 1 to N so that 1/(N+1) is the reference's test fraction; DIMPLE then
copies them into the new data (`dimple -R`) and gives flags, in the same
fraction, to reflections the reference lacks, usually those beyond its
resolution (CCP4 `freerflag COMPLETE`).

Which value marks the test set is read from the flags: 0 when they run 0 to 19 as
CCP4 writes them; with only 0 and 1, the rarer of the two (mmCIF `status` 'f'
becomes 0; PHENIX writes 1).

Where the data's point group allows another indexing (its twin laws: in I 2 3,
h,k,l and -h,-l,-k), the reference may be indexed the other way, and its flags
would land on the wrong reflections. If the reference has amplitudes or
intensities, they are correlated with the data's in each setting, and the
reference is reindexed when another setting fits clearly better. Without them
the check cannot be made, and the result says so.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import gemmi
import numpy as np

COLUMNS = ("FreeR_flag", "FREE", "RFREE", "FREER", "R-free-flags", "FreeRflag")
CELL_TOLERANCE = 0.05  # a length or angle more than 5% away is another crystal form
CLEARLY_BETTER = 0.1  # how much higher another setting's correlation must be
FEWEST_COMMON = 100  # reflections in common, below which the settings are not compared


class FreeSetError(ValueError):
    """The reference cannot give this data its free set; the message says why."""


@dataclass
class Reference:
    path: Path  # the flags as DIMPLE gets them
    column: str  # the reference's own column
    test_value: int
    test_fraction: float
    copied: int  # the data's reflections whose flags come from the reference
    extended: int  # those DIMPLE gives new flags
    # The indexing check: the other settings the data allow, the correlation of
    # intensities in each (identity first), and the one applied, if not the identity.
    settings: list[str] | None = None
    correlations: dict[str, float] | None = None
    reindexed: str | None = None

    @property
    def unchecked(self) -> bool:
        """The data allow another indexing, which could not be checked."""
        return bool(self.settings) and self.correlations is None


def read_reflections(path: Path) -> gemmi.Mtz:
    """An MTZ, or the first reflection block of an mmCIF file, as an MTZ."""
    try:
        if _is_mtz(path):
            return gemmi.read_mtz_file(str(path))
        blocks = gemmi.as_refln_blocks(gemmi.cif.read(str(path)))
    except (RuntimeError, ValueError, OSError) as error:
        raise FreeSetError(f"{path.name} cannot be read: {error}") from None
    for block in blocks:
        if block.default_loop is not None:
            return gemmi.CifToMtz().convert_block_to_mtz(block)
    raise FreeSetError(f"{path.name} holds no reflections")


def _is_mtz(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(4) == b"MTZ "


def free_column(mtz: gemmi.Mtz, name: str) -> str:
    for label in COLUMNS:
        column = mtz.column_with_label(label)
        if column is not None and column.type == "I":
            return label
    raise FreeSetError(f"{name} has no free-R flags (looked for {', '.join(COLUMNS)})")


def test_value(flags: np.ndarray, name: str) -> int:
    values, counts = np.unique(flags, return_counts=True)
    values = values.astype(int)
    if len(values) < 2:
        raise FreeSetError(f"{name} has no test set: every reflection has the same free-R flag")
    if set(values) <= {0, 1}:
        return int(values[np.argmin(counts)])
    if 0 not in values:
        raise FreeSetError(f"{name}: free-R flags {values.min()} to {values.max()}, none 0")
    return 0


def check_symmetry(reference: gemmi.Mtz, data: gemmi.Mtz, name: str) -> None:
    """The same point group and nearly the same cell, or the flags mean nothing here."""
    ref_pg, data_pg = reference.spacegroup.point_group_hm(), data.spacegroup.point_group_hm()
    if ref_pg != data_pg:
        raise FreeSetError(
            f"{name} is {reference.spacegroup.hm} (point group {ref_pg}), "
            f"the data {data.spacegroup.hm} ({data_pg})"
        )
    for got, want, what in zip(
        reference.cell.parameters, data.cell.parameters, "abcαβγ", strict=True
    ):
        if abs(got - want) > CELL_TOLERANCE * want:
            raise FreeSetError(f"{name}: cell {what} is {got:.2f}, the data's {want:.2f}")


def _hkl(mtz: gemmi.Mtz, sg: gemmi.SpaceGroup, op: gemmi.Op | None = None) -> np.ndarray:
    """Miller indices, reindexed by `op` if given, mapped to the space group's
    asymmetric unit, one row each."""
    hkl = np.array(mtz.make_miller_array(), dtype=np.int32).tolist()
    if op is not None:
        hkl = [op.apply_to_hkl(h) for h in hkl]
    asu = gemmi.ReciprocalAsu(sg)
    ops = sg.operations()
    return np.array([asu.to_asu(h, ops)[0] for h in hkl], dtype=np.int32)


def _hkl_text(op: gemmi.Op) -> str:
    """A reindexing as crystallographers write it, e.g. -h,-l,-k."""
    return op.as_hkl().triplet("h")


def _intensities(mtz: gemmi.Mtz) -> np.ndarray | None:
    """Each reflection's intensity, or the square of its amplitude; None if neither."""
    for kind, power in (("J", 1), ("F", 2)):
        for column in mtz.columns:
            if column.type == kind:
                return np.array(column, dtype=float) ** power
    return None


def _table(hkl: np.ndarray, values: np.ndarray) -> dict[tuple, float]:
    keep = ~np.isnan(values)
    return dict(zip(map(tuple, hkl[keep].tolist()), values[keep].tolist(), strict=True))


def choose_setting(
    reference: gemmi.Mtz, data: gemmi.Mtz
) -> tuple[list[str], dict[str, float] | None, gemmi.Op | None]:
    """The data's other settings, the correlation in each, and the one to apply."""
    laws = gemmi.find_twin_laws(data.cell, data.spacegroup, 3.0, False)
    settings = [_hkl_text(op) for op in laws]
    ours, theirs = _intensities(data), _intensities(reference)
    if not laws or ours is None or theirs is None:
        return settings, None, None
    measured = _table(_hkl(data, data.spacegroup), ours)
    correlations, ops = {}, [gemmi.Op("x,y,z"), *laws]
    for op in ops:
        table = _table(_hkl(reference, data.spacegroup, op), theirs)
        common = [h for h in table if h in measured]
        if len(common) < FEWEST_COMMON:
            return settings, None, None
        a = np.array([table[h] for h in common])
        b = np.array([measured[h] for h in common])
        cc = float(np.corrcoef(a, b)[0, 1]) if a.std() and b.std() else float("nan")
        if np.isnan(cc):
            return settings, None, None
        correlations[_hkl_text(op)] = round(cc, 3)
    best = max(ops, key=lambda op: correlations[_hkl_text(op)])
    gain = correlations[_hkl_text(best)] - correlations["h,k,l"]
    return settings, correlations, best if gain >= CLEARLY_BETTER else None


def prepare(source: Path, merged: Path, out: Path, name: str | None = None) -> Reference:
    """Rewrite the reference's flags for DIMPLE in `out`, and count what it covers."""
    name = name or source.name
    reference = read_reflections(source)
    data = gemmi.read_mtz_file(str(merged))
    check_symmetry(reference, data, name)
    column = free_column(reference, name)
    flags = np.array(reference.column_with_label(column), dtype=float)
    settings, correlations, op = choose_setting(reference, data)
    hkl = _hkl(reference, data.spacegroup, op)
    keep = ~np.isnan(flags)
    flags, hkl = flags[keep].astype(int), hkl[keep]
    value = test_value(flags, name)
    test = flags == value
    fraction = float(test.mean())
    if not 0.005 <= fraction <= 0.25:
        raise FreeSetError(f"{name}: {fraction:.1%} of reflections in the test set")
    hkl, first = np.unique(hkl, axis=0, return_index=True)
    test = test[first]
    working = max(1, round(1 / fraction) - 1)
    rewritten = np.where(test, 0, 1 + np.arange(len(test)) % working)

    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = data.spacegroup
    mtz.set_cell_for_all(data.cell)
    mtz.add_dataset("reference")
    mtz.add_column("FreeR_flag", "I")
    mtz.set_data(np.column_stack([hkl, rewritten]).astype(np.float32))
    mtz.history = [f"rapd3: free-R flags of {name}, column {column}, test set {value} -> 0"]
    if op is not None:
        mtz.history.append(f"rapd3: reindexed {_hkl_text(op)} to match the data")
    mtz.write_to_file(str(out))

    data_hkl = _hkl(data, data.spacegroup)
    known = {tuple(h) for h in hkl}
    copied = sum(tuple(h) in known for h in data_hkl)
    return Reference(
        path=out,
        column=column,
        test_value=value,
        test_fraction=fraction,
        copied=copied,
        extended=len(data_hkl) - copied,
        settings=settings,
        correlations=correlations,
        reindexed=_hkl_text(op) if op is not None else None,
    )


def flagged(ready: Reference, merged: Path, out: Path) -> Path:
    """The merged data with the reference's flags in place of its own, for a program that
    takes its free set from the data.

    A reflection the reference lacks is put in the test set or not by its index, in the
    reference's fraction, so it is the same in every dataset of the crystal form.
    """
    data = gemmi.read_mtz_file(str(merged))
    reference = gemmi.read_mtz_file(str(ready.path))
    column = next(c for c in data.columns if c.label == "FreeR_flag")
    flags = np.array(reference.column_with_label("FreeR_flag"), dtype=int)
    hkl = _hkl(reference, data.spacegroup)
    known = {tuple(h): int(f) for h, f in zip(hkl.tolist(), flags, strict=True)}
    sets = int(flags.max()) + 1

    def flag(h: tuple) -> int:
        if h in known:
            return known[h]
        digest = hashlib.blake2b(repr(h).encode(), digest_size=8).digest()
        return int.from_bytes(digest, "big") % sets

    rows = np.array(data.array, copy=True)
    rows[:, column.idx] = [flag(tuple(h)) for h in _hkl(data, data.spacegroup).tolist()]
    data.set_data(rows)
    data.history = [*_done(reference), *data.history]
    data.write_to_file(str(out))
    return out


def _done(reference: gemmi.Mtz) -> list[str]:
    """What `prepare` did, as it wrote it in the file."""
    return [line for line in reference.history if line.startswith("rapd3:")]


def used(ready: Reference, ref: dict) -> dict:
    """The summary's free set for a reference made ready: which file, and what was done."""
    done = {
        "kind": "reference",
        "sha256": ref["sha256"],
        "project_id": ref["project_id"],
        "file_name": ref["name"],
        "copied": ready.copied,
        "extended": ready.extended,
        "indexing": "reindexed"
        if ready.reindexed
        else ("unchecked" if ready.unchecked else "checked" if ready.settings else None),
        "reindexed": ready.reindexed,
    }
    return {k: v for k, v in done.items() if v is not None}
