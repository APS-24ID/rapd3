"""The `characterise/1` summary, from mxi's files for each wedge."""

import math
from collections.abc import Sequence
from pathlib import Path

import h5py
import hdf5plugin  # noqa: F401  (registers the filters mxi's files are written with)
import numpy as np

from rapd3_pipelines import plots
from rapd3_pipelines.mxi_characterise.lattice import Fit, lattices
from rapd3_pipelines.mxi_characterise.wedges import Wedge, image_numbers
from rapd3_pipelines.wrappers.mxi import read_summary

INDEXED = 1 << 2  # DIALS's reflection flag, which mxi keeps

RESOLUTION_METHOD = "spot extent (mxi index)"


def by_image(rflx: Path) -> tuple[dict[int, int], dict[int, int]]:
    """Spots, and of them those indexed, image by image, from an .rflx's reflections.

    A spot's image is where its centre's z falls: image n spans z from n - 1 to n."""
    with h5py.File(rflx, "r") as f:
        if "reflections/0/xyzobs.px.value" not in f:
            return {}, {}
        r = f["reflections/0"]
        z = r["xyzobs.px.value"][:, 2]
        flags = r["flags"][()] if "flags" in r else np.zeros(len(z), dtype=np.int64)
    ok = np.isfinite(z)
    image = np.floor(z[ok]).astype(int) + 1
    indexed = (flags[ok] & INDEXED) > 0
    return _counts(image), _counts(image[indexed])


def _counts(image: np.ndarray) -> dict[int, int]:
    numbers, counts = np.unique(image, return_counts=True)
    return {int(n): int(c) for n, c in zip(numbers, counts, strict=True)}


def images(
    wedges: list[Wedge],
    first: int,
    spots: dict[int, int],
    indexed: dict[int, int | None] | None = None,
) -> list[dict]:
    """The summary's `images`: each image's angle, spots and, where its wedge was
    indexed, how many of them its lattice indexed."""
    out = []
    for w, numbers in zip(wedges, image_numbers(wedges, first), strict=True):
        for i, n in enumerate(numbers):
            out.append(
                {
                    "image": n,
                    "omega": round(w.start + i * w.width, 4),
                    "width": w.width,
                    "spots": spots.get(n, 0),
                    "indexed": (indexed or {}).get(n),
                }
            )
    return out


def _value(v: float) -> dict:
    return {"value": round(float(v), 4), "su": None}


def cell(parameters) -> dict:
    keys = ("a", "b", "c", "alpha", "beta", "gamma")
    return {k: _value(v) for k, v in zip(keys, parameters, strict=True)}


def _choice(fit: Fit) -> dict:
    return {"lattice": fit.lattice, "cell": cell(fit.cell), "distortion": round(fit.distortion, 3)}


def lattice(index_step: dict, from_images: list[int]) -> dict | None:
    """The summary's `lattice` from a wedge's `mxi index` summary, or None without a cell."""
    p1 = index_step.get("cell")
    if not p1 or len(p1) != 6 or any(v is None for v in p1):
        return None
    fits = lattices(tuple(p1))
    return {
        "cell": cell(p1),
        "lattice": _choice(fits[0]),
        "alternatives": [_choice(f) for f in fits[1:]],
        "indexed_fraction": round(float(index_step.get("indexed_fraction") or 0.0), 4),
        "from_images": from_images,
    }


def resolution_estimate(index_step: dict) -> dict | None:
    d = index_step.get("d_min")
    if d is None or not math.isfinite(d) or d <= 0:
        return None
    return {"d": round(float(d), 2), "method": RESOLUTION_METHOD}


SHELLS = 10  # as many as mxi prints; it records its table in finer ones


def spots_by_resolution(find_step: dict) -> list[tuple[float, float, int]]:
    """mxi find's table: each shell's limits, in 1/d², of equal steps, and its spots."""
    t = find_step["spots_by_resolution"]
    rows = list(zip(t["d_max"], t["d_min"], t["spots"], strict=True))
    if not rows:
        return []
    every = -(-len(rows) // SHELLS)
    out = []
    for i in range(0, len(rows), every):
        part = rows[i : i + every]
        # The first has no lower limit, which mxi writes as 0 Å
        low = 1 / part[0][0] ** 2 if part[0][0] else 0.0
        out.append((low, 1 / part[-1][1] ** 2, sum(int(n) for _, _, n in part)))
    return out


def blocks(
    strong: list[Path],
    wedges: list[Wedge],
    numbers: list[list[int]],
    longer: dict[int, tuple[float, float, float]],
    pictures: Sequence[dict] = (),
) -> list[dict]:
    """What the summary does not hold: what mxi found that a person should see, the images
    (`pictures`, made already), and the spots by resolution, a line for each wedge.
    `longer`: by wedge, the longest cell edge that had to be allowed to index it, and the
    fraction indexed before and with it."""

    def step(k: int) -> dict:
        steps = [x for x in read_summary(strong[k]) if x.get("program") == "mxi_find"]
        return steps[-1] if steps else {}

    def named(k: int) -> str:
        first, last = numbers[k][0], numbers[k][-1]
        return f"Image {first}" if first == last else f"Images {first}–{last}"

    def by_resolution():
        traces, d_min = [], []
        for k, wedge in enumerate(wedges):
            found = step(k)
            shells = spots_by_resolution(found) if found.get("spots_by_resolution") else []
            if not shells:
                continue
            d_min.append(shells[-1][1] ** -0.5)
            traces.append(
                {
                    "name": f"{named(k)}, {wedge.start % 360:g}°",
                    "x": [round((low + high) / 2, 5) for low, high, _ in shells],
                    "y": [n for *_, n in shells],
                    "mode": "lines+markers",
                }
            )
        if not traces:
            return None
        axis = plots.resolution_axis(min(d_min))
        return plots.plot("Spots by resolution", axis, "Spots in the shell", traces)

    def ice():
        for k in range(len(strong)):
            if rings := step(k).get("ice_rings"):
                have = "has" if len(numbers[k]) == 1 else "have"
                at = ", ".join(f"{d:.2f}" for d in rings)
                yield f"{named(k)} {have} spots crowding {at} Å, where ice diffracts."

    def remarks():
        said = list(ice())
        for k, (edge, before, after) in sorted(longer.items()):
            said.append(
                f"{named(k)} indexed only once cell edges up to {edge:g} Å were allowed: "
                f"{after:.0%} of the spots, and {before:.0%} before."
            )
        return plots.noticing(said)

    return plots.gather(remarks, *(lambda p=p: p for p in pictures), by_resolution)
