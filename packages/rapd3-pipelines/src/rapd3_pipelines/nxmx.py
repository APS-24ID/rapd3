"""The experiment's geometry from an NXmx master file, as a program without a NeXus
reader needs it (XDS).

The directions are the file's own: every axis with its vector, along the chain of
`depends_on` it hangs from, not an assumption about one beamline. They are given in the
detector's frame, x along its fast axis and y along its slow one, in which NE-CAT's
geometry reads as it is usually written: the rotation axis is 1 0 0.
"""

import math
from dataclasses import dataclass, field
from pathlib import Path

import h5py
import hdf5plugin  # noqa: F401  (the pixel mask may be compressed)
import numpy as np

DETECTOR = "/entry/instrument/detector"
LENGTHS = {"m": 1e3, "meter": 1e3, "metre": 1e3, "mm": 1.0, "um": 1e-3, "µm": 1e-3}  # to mm


class GeometryError(Exception):
    """The master does not say what is needed: which part is missing."""


@dataclass
class Geometry:
    """Lengths in mm, angles in degrees, vectors in the detector's frame."""

    wavelength: float
    distance: float  # from the crystal to the detector plane, along its normal
    origin: tuple[float, float]  # where that normal meets the plane, px, pixel 1 centred at 1
    beam: tuple[float, float, float]
    axis: tuple[float, float, float]
    polarization_normal: tuple[float, float, float]
    size: tuple[int, int]  # fast, slow
    pixel: tuple[float, float]
    start: float
    width: float
    images: int
    saturation: float | None = None
    sensor: tuple[str, float] | None = None  # its material and thickness
    masked: list[tuple[int, int, int, int]] = field(default_factory=list)


def _text(value) -> str:
    value = value[()] if isinstance(value, h5py.Dataset) else value
    if isinstance(value, np.ndarray):
        value = value.flat[0]
    return value.decode() if isinstance(value, bytes) else str(value)


def _unit(ds: h5py.Dataset) -> str:
    return _text(ds.attrs.get("units", "")).strip()


def _mm(ds: h5py.Dataset) -> float:
    return float(np.ravel(ds[()])[0]) * LENGTHS.get(_unit(ds), 1e3)


def _rotation(axis: np.ndarray, degrees: float) -> np.ndarray:
    """The matrix of a right-handed turn about `axis`."""
    x, y, z = axis / np.linalg.norm(axis)
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + s * k + (1 - c) * k @ k


def _above(f: h5py.File, ds: h5py.Dataset) -> h5py.Dataset | None:
    """The axis this one hangs from, or None at the end of the chain."""
    name = _text(ds.attrs.get("depends_on", ".")).strip()
    if name in (".", ""):
        return None
    found = f.get(name) or ds.parent.get(name)
    if found is None:
        raise GeometryError(f"{ds.name} depends on {name}, which is not in the file")
    return found


def _place(f: h5py.File, ds: h5py.Dataset | None, point: np.ndarray, *, direction: bool):
    """A point, or a direction, carried through every axis from `ds` up."""
    while ds is not None:
        vector = np.array(ds.attrs["vector"], dtype=float)
        value = float(np.ravel(ds[()])[0])
        unit = _unit(ds)
        turns = _text(ds.attrs.get("transformation_type", "")) == "rotation" or (
            unit.startswith("deg") or unit.startswith("rad")
        )
        if turns:
            degrees = math.degrees(value) if unit.startswith("rad") else value
            point = _rotation(vector, degrees) @ point
        elif not direction:
            point = point + vector * value * LENGTHS.get(unit, 1e3)
        if not direction and "offset" in ds.attrs:
            scale = LENGTHS.get(
                _text(ds.attrs.get("offset_units", ds.attrs.get("units", "m"))), 1e3
            )
            point = point + np.array(ds.attrs["offset"], dtype=float) * scale
        ds = _above(f, ds)
    return point


def _scan_axis(f: h5py.File, frames: int) -> h5py.Dataset:
    """The goniometer axis that turns: the one with an angle for every image."""
    seen = []
    transforms = f.get("/entry/sample/transformations")
    seen += list(transforms.values()) if transforms is not None else []
    seen += [f[k] for k in ("/entry/data/omega", "/entry/data/phi") if k in f]
    for ds in seen:
        if not isinstance(ds, h5py.Dataset) or "vector" not in ds.attrs:
            continue
        if ds.size == frames and (frames == 1 or ds[0] != ds[1]):
            return ds
    raise GeometryError("no goniometer axis with an angle for each image")


def _runs(flags: np.ndarray) -> list[tuple[int, int]]:
    """The first and last index of each run of true values."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], flags.astype(np.int8), [0]))))
    return [(int(a), int(b) - 1) for a, b in zip(edges[::2], edges[1::2], strict=True)]


def _masked(detector: h5py.Group) -> list[tuple[int, int, int, int]]:
    """The gaps between modules, where whole rows or columns are masked: the pixels
    either side of each, x then y, counted from 1."""
    ds = detector.get("pixel_mask")
    if ds is None:
        ds = detector.get("detectorSpecific/pixel_mask")
    if ds is None or ds.ndim != 2:
        return []
    try:
        mask = ds[()] != 0
    except OSError:  # a filter this Python lacks: XDS's own plug-in has the mask
        return []
    ny, nx = mask.shape
    columns = [(a, b + 2, 0, ny + 1) for a, b in _runs(mask.all(axis=0))]
    rows = [(0, nx + 1, a, b + 2) for a, b in _runs(mask.all(axis=1))]
    return columns + rows


def read_geometry(master: Path) -> Geometry:
    try:
        with h5py.File(master, "r", locking=False) as f:
            return _read(f)
    except KeyError as error:
        raise GeometryError(f"{Path(master).name}: {error.args[0]}") from None


def _read(f: h5py.File) -> Geometry:
    detector = f[DETECTOR]
    frames, ny, nx = _shape(f)
    pixel = (_mm(detector["x_pixel_size"]), _mm(detector["y_pixel_size"]))
    module = detector.get("module")
    if module is not None and "module_offset" in module:
        fast_ds, slow_ds = module["fast_pixel_direction"], module["slow_pixel_direction"]
        fast = _place(
            f, _above(f, fast_ds), np.array(fast_ds.attrs["vector"], float), direction=True
        )
        slow = _place(
            f, _above(f, slow_ds), np.array(slow_ds.attrs["vector"], float), direction=True
        )
        corner = _place(f, module["module_offset"], np.zeros(3), direction=False)
    else:  # the older, flat description: a detector square to the beam
        fast, slow = np.array([-1.0, 0, 0]), np.array([0, -1.0, 0])
        centre = [float(detector[k][()]) for k in ("beam_center_x", "beam_center_y")]
        distance = detector.get("distance", detector.get("detector_distance"))
        if distance is None:
            raise GeometryError("no detector distance")
        corner = np.array([0, 0, _mm(distance)]) - fast * centre[0] * pixel[0]
        corner = corner - slow * centre[1] * pixel[1]
    fast, slow = fast / np.linalg.norm(fast), slow / np.linalg.norm(slow)
    frame = np.array([fast, slow, np.cross(fast, slow)])

    def turned(v) -> tuple[float, float, float]:
        out = frame @ np.array(v, dtype=float)
        return tuple(float(round(x, 6)) + 0.0 for x in out)

    place = frame @ corner
    omega = _scan_axis(f, frames)
    axis = _place(f, _above(f, omega), np.array(omega.attrs["vector"], float), direction=True)
    angles = np.ravel(omega[()]).astype(float)
    width = float(np.median(np.diff(angles))) if angles.size > 1 else _width(f, omega)
    if width < 0:  # the same turn the other way about
        axis, width, angles = -axis, -width, -angles
    wavelength = next(
        (
            float(np.ravel(f[k][()])[0])
            for k in (
                "/entry/instrument/beam/incident_wavelength",
                "/entry/sample/beam/incident_wavelength",
            )
            if k in f
        ),
        None,
    )
    if wavelength is None:
        raise GeometryError("no wavelength")
    sensor = None
    if "sensor_material" in detector and "sensor_thickness" in detector:
        sensor = (_text(detector["sensor_material"]), _mm(detector["sensor_thickness"]))
    saturation = detector.get("saturation_value")
    return Geometry(
        wavelength=wavelength,
        distance=float(place[2]),
        # the corner is pixel 1's outer edge, which counts as 0.5
        origin=(float(-place[0] / pixel[0] + 0.5), float(-place[1] / pixel[1] + 0.5)),
        beam=turned([0, 0, 1]),
        axis=turned(axis / np.linalg.norm(axis)),
        polarization_normal=turned([0, 1, 0]),
        size=(nx, ny),
        pixel=pixel,
        start=float(angles[0]),
        width=width,
        images=frames,
        saturation=float(np.ravel(saturation[()])[0]) if saturation is not None else None,
        sensor=sensor,
        masked=_masked(detector),
    )


def _width(f: h5py.File, omega: h5py.Dataset) -> float:
    for name in (f"{omega.name}_increment_set", f"{omega.name}_range_average"):
        if name in f:
            return float(np.ravel(f[name][()])[0])
    raise GeometryError("no rotation width for a single image")


def _shape(f: h5py.File) -> tuple[int, int, int]:
    """The images, rows and columns of the frames, over all its data files."""
    data = f["/entry/data"]
    if "data" in data and data["data"].ndim == 3:
        return data["data"].shape
    shapes = [data[k].shape for k in sorted(data) if k.startswith("data_")]
    if not shapes:
        raise GeometryError("no frames under /entry/data")
    return sum(s[0] for s in shapes), shapes[0][1], shapes[0][2]


def link_images(master: Path, folder: Path, name: str = "x_master.h5") -> Path:
    """The dataset under a short name, for a program that finds a master by its name's
    form: `x_master.h5`, with its data files beside it as it calls them. Returns it.

    The path XDS is given has a limited length, and it takes no master called `.nxs`,
    as some of NE-CAT's are. The files are links: nothing is copied.
    """
    master = Path(master).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    names: set[str] = set()
    with h5py.File(master, "r", locking=False) as f:
        data = f["/entry/data"]
        for key in data:
            link = data.get(key, getlink=True)
            if isinstance(link, h5py.ExternalLink):
                names.add(link.filename)
            elif isinstance(data[key], h5py.Dataset) and data[key].is_virtual:
                names |= {v.file_name for v in data[key].virtual_sources()}
    for file in sorted(names - {"."}):
        if Path(file).is_absolute() or ".." in Path(file).parts:
            continue  # found from the master itself, wherever the master is
        link = folder / file
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(master.parent / file)
    out = folder / name
    out.symlink_to(master)
    return out
