"""What the reductions share: the pieces of a `reduce/1` summary that do not depend on
which program made them."""

import math
from pathlib import Path
from typing import Any

import gemmi

from rapd3.runner.pipeline import Context
from rapd3_pipelines import plots

CELL = ("a", "b", "c", "alpha", "beta", "gamma")


def space_group(symbol: str | int) -> dict:
    sg = gemmi.SpaceGroup(symbol)
    return {"number": sg.number, "symbol": sg.hm}


def cell(values: list[float], su: list[float] | None = None) -> dict:
    """`su` below a millionth is an angle the symmetry fixes, not a measurement of one."""
    known = [s if s and s > 1e-6 else None for s in su] if su else [None] * 6
    return {k: {"value": values[i], "su": known[i]} for i, k in enumerate(CELL)}


def no_signal(summary: dict, cc_half_limit: float) -> str | None:
    """Why the scaled data hold no signal, or None if they do.

    The lowest-resolution shell is the strongest: if even its CC½ is below the limit
    that cuts the resolution, no resolution would pass. Where there is no CC½, as with
    too few repeated measurements, the mean I/σ(I) must reach 1.
    """
    statistics = summary.get("statistics") or {}
    cc_half = (statistics.get("inner") or {}).get("cc_half")
    if cc_half is not None:
        if cc_half >= cc_half_limit:
            return None
        said = round(cc_half, 2) + 0.0  # never "-0.00"
        return f"No measurable signal: CC½ is {said:.2f} even in the lowest-resolution shell."
    i_over_sigma = (statistics.get("overall") or {}).get("mean_i_over_sigma")
    if i_over_sigma is None or i_over_sigma >= 1:
        return None
    return f"No measurable signal: the mean I/σ(I) is {round(i_over_sigma, 1) + 0.0:.1f}."


def isa(a: float | None, b: float | None) -> float | None:
    """ISa for the error model σ'² = a²[σ² + (bI)²]: I/σ' tends to 1/(a·b) as I grows."""
    if not a or not b or a <= 0 or b <= 0:
        return None
    return 1.0 / (a * b)


PERCENT = ("percent_possible", "percent_possible_ellipsoidal", "anom_percent_possible")
NEVER_BELOW_0 = (*PERCENT, "multiplicity", "anom_multiplicity", "r_merge", "r_meas", "r_pim")


def shell(figures: dict[str, Any]) -> dict:
    """A shell's figures as the contract takes them: no NaN, a percentage no more than
    100 (a program's rounding may pass it), and nothing the program did not give."""
    out = {}
    for key, value in figures.items():
        if value is None or (isinstance(value, float) and not math.isfinite(value)):
            continue
        if key in NEVER_BELOW_0 and value < 0:
            continue  # a figure the program could not work out
        out[key] = min(value, 100.0) if key in PERCENT else value
    return out


def clean(summary: dict) -> dict:
    """A partial summary: the parts not reached yet left out."""
    return {k: v for k, v in summary.items() if v is not None}


def timing(ctx: Context, names: dict[str, str] | None = None) -> dict[str, float]:
    """Each program's wall-clock seconds, as the runner timed it, by the names given."""
    out: dict[str, float] = {}
    for call in ctx.runner.calls:
        name = (names or {}).get(call.name, call.name)
        out[name] = round(out.get(name, 0.0) + call.seconds, 3)
    return out


def write_log(workdir: Path, name: str, parts: list[tuple[str, Path]]) -> Path:
    """The programs' logs, in the order they ran, as one UTF-8 file."""
    log = workdir / name
    log.write_text(
        "\n".join(
            f"==== {title}\n{path.read_text(errors='replace')}"
            for title, path in parts
            if path.is_file()
        )
        or "Nothing was run.\n"
    )
    return log


def symmetry_table(elements: list[dict], figure: str, label: str) -> dict | None:
    """The display block of how the symmetry was chosen: each element of the lattice, its
    correlation and one more figure, and whether the program took it to be there."""
    return plots.table(
        "How the symmetry was chosen",
        ["Element", "CC", label, "In the data"],
        [
            [e["element"], e["cc"], e[figure], "present" if e["present"] else "not seen"]
            for e in elements
        ],
    )
