"""A diffraction image as a picture a web page can show, with the marks to draw over it.

The picture is plain: the spots found and the resolution rings go beside it, as fractions
of its size, so a page can draw them and a person can switch them off (`marks` and `rings`
of the contract's image block).

A 16M frame is four times too wide for a page. Each block of pixels becomes one, of the
largest count in it: averaged, a spot of a few pixels would fade into the background.
"""

import math
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

import h5py
import hdf5plugin  # noqa: F401  (the frames and the mask are compressed)
import numpy as np

from rapd3_pipelines.mxi_reduce import frame_bits
from rapd3_pipelines.nxmx import DETECTOR

WIDTH = 1100  # the most pixels a picture is wide
GAP = 214  # the grey of what was not measured: gaps between modules, masked pixels
BLACK = 16  # what is drawn black, in multiples of the background's rise near the beam
RINGS = (8, 4, 3, 2, 1.5, 1.2, 1)  # Å
MOST_TILT = 2.0  # degrees off square to the beam: refinement gives a flat detector up to one
INDEXED = 1 << 2  # DIALS's reflection flag, which mxi keeps


@dataclass
class Picture:
    """Counts, one for each block of `block` x `block` pixels, -1 where none was measured.
    The last row and column may reach past the frame's edge."""

    counts: np.ndarray
    block: int

    def fraction(self, x, y) -> tuple:
        """Where a point of the frame is, as fractions of the picture's width and height.
        In pixels from the frame's corner, as DIALS and mxi count: a pixel's centre is at a
        half, so its place needs no shift."""
        rows, columns = self.counts.shape
        return x / (columns * self.block), y / (rows * self.block)


@dataclass
class Panel:
    """A flat detector: lengths in mm, the beam's place in pixels from the frame's corner."""

    wavelength: float
    distance: float  # along the beam
    centre: tuple[float, float]
    pixel: tuple[float, float]
    tilt: float  # degrees between the beam and the detector's normal


def read_frame(master: Path, number: int) -> np.ndarray:
    """Image `number` of a master, counted from 1, with -1 for each pixel that was not
    measured: masked, or with the largest count its type holds, by which a detector says
    that it has none or overflowed."""
    bits = frame_bits(master)
    with h5py.File(master, "r", locking=False) as f:
        frame = _frame(f["/entry/data"], number - 1)
        mask = None
        for name in ("pixel_mask", "detectorSpecific/pixel_mask"):
            if f"{DETECTOR}/{name}" in f:
                mask = f[f"{DETECTOR}/{name}"][()]
                break
    bad = frame < 0
    if frame.dtype.kind in "iu":
        bad |= frame >= np.iinfo(frame.dtype).max
        if bits and bits < frame.dtype.itemsize * 8:  # stored narrower than declared
            bad |= frame >= 2**bits - 1
    if mask is not None and mask.shape == frame.shape:
        bad |= mask != 0
    out = np.clip(frame.astype(np.int64), -1, np.iinfo(np.int32).max).astype(np.int32)
    out[bad] = -1
    return out


def _frame(data: h5py.Group, index: int) -> np.ndarray:
    if "data" in data and data["data"].ndim == 3:
        return data["data"][index]
    for key in sorted(k for k in data if k.startswith("data_")):
        if index < len(data[key]):
            return data[key][index]
        index -= len(data[key])
    raise IndexError("the master has no such image")


def shrink(frame: np.ndarray, width: int = WIDTH) -> Picture:
    """The largest measured count of each block, for a picture at most `width` wide."""
    ny, nx = frame.shape
    b = max(1, math.ceil(nx / width))
    rows, columns = math.ceil(ny / b), math.ceil(nx / b)
    padded = np.full((rows * b, columns * b), -1, dtype=frame.dtype)
    padded[:ny, :nx] = frame
    return Picture(padded.reshape(rows, b, columns, b).max(axis=(1, 3)), b)


def grey(counts: np.ndarray) -> np.ndarray:
    """Counts as 8-bit grey, dark on white, with an even light grey where none was measured.

    White is the background's middle over the whole detector. The scale is how far above it
    the background rises near the beam, where it is strongest (the 95th percentile: spots
    are far fewer), so that stays a light grey. It is an asinh: even near the background,
    slow far above, so weak spots show beside strong ones."""
    out = np.full(counts.shape, GAP, dtype=np.uint8)
    measured = counts >= 0
    if not measured.any():
        return out
    values = counts[measured].astype(np.float64)
    middle, high = np.percentile(values, (50, 95))
    above = np.clip(values - middle, 0, None) / max(1.0, high - middle)
    level = np.arcsinh(above / 2) / np.arcsinh(BLACK / 2)
    out[measured] = np.round(255 * (1 - np.clip(level, 0, 1)))
    return out


def write_png(path: Path, picture: np.ndarray) -> Path:
    """An 8-bit grey PNG: a header, the rows, each led by its filter (0: none), an end."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows, columns = picture.shape
    lines = np.zeros((rows, columns + 1), dtype=np.uint8)
    lines[:, 1:] = picture
    header = struct.pack(">IIBBBBB", columns, rows, 8, 0, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(lines.tobytes(), 6))
        + chunk(b"IEND", b"")
    )
    return path


def read_panel(rflx: Path) -> Panel:
    """The detector as mxi has it in an .rflx: after `find`, the image file's; after
    `index`, as refined with the lattice."""
    with h5py.File(rflx, "r") as f:
        beam = f["experiments/beam/0"].attrs
        panel = f["experiments/detector/0/panels/0"].attrs
        wavelength = float(beam["wavelength"])
        # DIALS gives the direction from the crystal to the source: against the beam
        along = -np.array(beam["direction"], dtype=float)
        fast, slow, origin = (
            np.array(panel[k], dtype=float) for k in ("fast_axis", "slow_axis", "origin")
        )
        pixel = tuple(float(p) for p in panel["pixel_size"])
    along /= np.linalg.norm(along)
    normal = np.cross(fast, slow)
    normal /= np.linalg.norm(normal)
    distance = float(origin @ normal / (along @ normal))
    met = distance * along - origin
    return Panel(
        wavelength=wavelength,
        distance=distance,
        centre=(float(met @ fast / pixel[0]), float(met @ slow / pixel[1])),
        pixel=pixel,
        tilt=math.degrees(math.acos(min(1.0, abs(float(along @ normal))))),
    )


def rings(picture: Picture, panel: Panel) -> list[dict]:
    """The resolution rings that cross the picture; none for a tilted detector, on which
    they would not be circles."""
    if panel.tilt > MOST_TILT or panel.distance <= 0:
        return []
    rows, columns = picture.counts.shape
    width, height = columns * picture.block, rows * picture.block
    x, y = panel.centre
    farthest = math.hypot(max(x, width - x), max(y, height - y))
    nearest = math.hypot(max(0, -x, x - width), max(0, -y, y - height))
    centre = [round(float(v), 4) for v in picture.fraction(x, y)]
    out = []
    for d in RINGS:
        sine = panel.wavelength / (2 * d)
        if sine >= math.sqrt(0.5):  # scattered sideways or back
            continue
        radius = panel.distance * math.tan(2 * math.asin(sine)) / panel.pixel[0]
        if nearest < radius < farthest:
            out.append({"label": f"{d:g} Å", "centre": centre, "radius": round(radius / width, 4)})
    return out


def marks(picture: Picture, rflx: Path, number: int, *, indexed: bool, most: int):
    """The spots of image `number` in an .rflx, in groups, and how many it has. Of more than
    `most` the strongest are given. A spot's image is where its centre's z falls, as
    `mxi_characterise.summary.by_image` counts them."""
    with h5py.File(rflx, "r") as f:
        if "reflections/0/xyzobs.px.value" not in f:
            return [], 0
        r = f["reflections/0"]
        xyz = r["xyzobs.px.value"][()]
        flags = r["flags"][()] if "flags" in r else np.zeros(len(xyz), dtype=np.int64)
        strength = r["intensity.sum.value"][()] if "intensity.sum.value" in r else None
    here = np.flatnonzero(np.isfinite(xyz).all(axis=1) & (np.floor(xyz[:, 2]) + 1 == number))
    x, y = picture.fraction(xyz[here, 0], xyz[here, 1])
    inside = (x >= 0) & (x <= 1) & (y >= 0) & (y <= 1)
    here, points = here[inside], np.round(np.column_stack([x, y])[inside], 4)
    found = len(here)
    if found > most:
        order = np.argsort(-strength[here], kind="stable") if strength is not None else slice(None)
        here, points = here[order][:most], points[order][:most]
    chosen = (flags[here] & INDEXED) > 0
    groups = [("Indexed", chosen), ("Not indexed", ~chosen)] if indexed else [("Spots", here >= 0)]
    return [{"label": k, "points": points[at].tolist()} for k, at in groups if at.any()], found
