"""What the pipelines' display blocks share: the plots, and how they are put together.

Blocks are extras. They are read from what the programs already wrote, some of it only
in logs, whose format may change: so each is made on its own by `gather`, and one that
cannot be made, or that the contract would refuse, is left out and the result stands.
"""

import logging
from collections.abc import Callable, Iterable

from rapd3.contract.base import canonical_json
from rapd3.contract.blocks import BLOCKS_LIMIT, validate_blocks

log = logging.getLogger(__name__)

POINTS = 360  # the most points a plot by image takes, as mxi's report bins by the degree
RESOLUTIONS = (20, 10, 7, 5, 4, 3.5, 3, 2.5, 2.2, 2, 1.8, 1.6, 1.5, 1.4, 1.3, 1.2, 1.1, 1, 0.9, 0.8)


def binned(values: list, first: int, points: int = POINTS, *, digits: int = 3) -> tuple[list, list]:
    """Image numbers and the mean of each bin, for a value given image by image."""
    n = len(values)
    width = max(1, -(-n // points))
    xs, ys = [], []
    for start in range(0, n, width):
        part = [v for v in values[start : start + width] if v is not None]
        if part:
            xs.append(first + start + (min(width, n - start) - 1) / 2)
            ys.append(round(sum(part) / len(part), digits))
    return xs, ys


def every_image(found: dict[int, float | None]) -> tuple[list, int]:
    """Values by image number as `binned` takes them: one for each image, None where
    there is none, and the first image's number."""
    first = min(found)
    return [found.get(n) for n in range(first, max(found) + 1)], first


def plot(title: str, x: dict | str, y: dict | str, traces: list[dict]) -> dict:
    """A plot of lines; an axis is its title, or its whole layout."""
    axes = [{"title": {"text": a}} if isinstance(a, str) else a for a in (x, y)]
    return {
        "type": "plot",
        "title": title,
        "figure": {
            "data": [{"type": "scatter", "mode": "lines", **t} for t in traces],
            "layout": {"xaxis": axes[0], "yaxis": axes[1]},
        },
    }


def by_image(
    title: str, ytitle: str, traces: list[dict], *, ymin: float | None = 0, xtitle: str = "Image"
) -> dict:
    yaxis: dict = {"title": {"text": ytitle}}
    if ymin is not None:
        top = max((y for t in traces for y in t["y"] if y is not None), default=1)
        yaxis["range"] = [ymin, top * 1.05 if top > 0 else 1]
    return plot(title, xtitle, yaxis, traces)


def image_series(
    title: str, ytitle: str, found: dict[int, float | None], *, digits: int = 3
) -> dict | None:
    """The plot of one figure given image by image, or None where no image has it."""
    if all(v is None for v in found.values()):
        return None
    x, y = binned(*every_image(found), digits=digits)
    return by_image(title, ytitle, [{"x": x, "y": y}], ymin=0 if min(y) >= 0 else None)


def resolution_axis(d_min: float) -> dict:
    """An axis of 1/d², from 0 to the resolution `d_min`, marked in Å."""
    end = 1 / d_min**2
    ticks: list[float] = []
    for d in RESOLUTIONS:
        if end / 12 <= 1 / d**2 <= end and (not ticks or 1 / d**2 - ticks[-1] >= end / 9):
            ticks.append(1 / d**2)
    return {
        "title": {"text": "Resolution (Å)"},
        "range": [0, end],
        "tickvals": ticks,
        "ticktext": [f"{x**-0.5:.1f}" for x in ticks],
    }


def table(title: str, columns: list[str], rows: Iterable[list]) -> dict | None:
    rows = list(rows)
    if not rows:
        return None
    labels = [{"label": c} for c in columns]
    return {"type": "table", "title": title, "columns": labels, "rows": rows}


def noticing(remarks: Iterable[str | None]) -> dict | None:
    """What a program itself found that a person should see, a line each: every one is
    made by a fixed rule from figures it wrote."""
    said = [r for r in remarks if r]
    return {"type": "text", "title": "Worth noticing", "text": "\n".join(said)} if said else None


def gather(*makers: Callable[[], dict | None]) -> list[dict]:
    """The blocks the makers give, in order, without any that failed or is not valid. If
    all together are over the contract's limit, the largest go first."""
    out = []
    for make in makers:
        try:
            if block := make():
                validate_blocks([block])
                out.append(block)
        except Exception as error:  # an extra: the result is worth more than its blocks
            log.warning("a display block could not be made: %r", error)
    while out:
        try:
            validate_blocks(out)
            break
        except ValueError:
            out.remove(max(out, key=lambda b: len(canonical_json(b))))
            log.warning("a display block was left out: together over %d bytes", BLOCKS_LIMIT)
    return out


_BELOW = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def screw_axis(order: str, step: str, along: str) -> str:
    """ "4₁ along c", for a screw axis 4(1) or 41 along c."""
    return f"{order}{step.translate(_BELOW)} along {along}"
