"""The `characterise/1` summary, from mxi's files for each wedge."""

import math
from pathlib import Path

import h5py
import hdf5plugin  # noqa: F401  (registers the filters mxi's files are written with)
import numpy as np

from rapd3_pipelines.mxi_characterise.lattice import Fit, lattices
from rapd3_pipelines.mxi_characterise.wedges import Wedge, image_numbers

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
