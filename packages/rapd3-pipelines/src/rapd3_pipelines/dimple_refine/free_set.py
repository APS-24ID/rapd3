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
"""

from dataclasses import dataclass
from pathlib import Path

import gemmi
import numpy as np

COLUMNS = ("FreeR_flag", "FREE", "RFREE", "FREER", "R-free-flags", "FreeRflag")
CELL_TOLERANCE = 0.05  # a length or angle more than 5% away is another crystal form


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
        raise FreeSetError(f"{name}: every reflection has the same free-R flag")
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


def _hkl(mtz: gemmi.Mtz, sg: gemmi.SpaceGroup) -> np.ndarray:
    """Miller indices mapped to the space group's asymmetric unit, one row each."""
    hkl = np.array(mtz.make_miller_array(), dtype=np.int32)
    asu = gemmi.ReciprocalAsu(sg)
    ops = sg.operations()
    return np.array([asu.to_asu(tuple(map(int, h)), ops)[0] for h in hkl], dtype=np.int32)


def prepare(source: Path, merged: Path, out: Path, name: str | None = None) -> Reference:
    """Rewrite the reference's flags for DIMPLE in `out`, and count what it covers."""
    name = name or source.name
    reference = read_reflections(source)
    data = gemmi.read_mtz_file(str(merged))
    check_symmetry(reference, data, name)
    column = free_column(reference, name)
    flags = np.array(reference.column_with_label(column), dtype=float)
    hkl = _hkl(reference, data.spacegroup)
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
    )
