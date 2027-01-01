"""A diffraction image as a picture, with its marks and rings, on small invented frames."""

import math
import struct
import zlib

import h5py
import numpy as np
import pytest

from rapd3_pipelines import diffraction
from rapd3_pipelines.diffraction import Panel, Picture


def _master(path, frames, *, declared=None, mask=None):
    """A master over one data file, its virtual dataset declared wider if asked."""
    with h5py.File(path.with_name("x_000001.h5"), "w") as f:
        f["data"] = frames
    with h5py.File(path, "w") as f:
        layout = h5py.VirtualLayout(shape=frames.shape, dtype=declared or frames.dtype)
        layout[:] = h5py.VirtualSource("x_000001.h5", "data", shape=frames.shape)
        f.create_group("entry/data").create_virtual_dataset("data", layout)
        if mask is not None:
            f["entry/instrument/detector/pixel_mask"] = mask
    return path


@pytest.mark.parametrize("declared", [None, np.int32])
def test_masked_and_overflowed_pixels_are_not_measured(tmp_path, declared):
    frames = np.full((2, 3, 4), 7, dtype=np.uint16)
    frames[1, 0, 0], frames[1, 2, 3] = 65535, 60000
    mask = np.zeros((3, 4), dtype=np.uint32)
    mask[1, 2] = 1
    master = _master(tmp_path / "x.nxs", frames, declared=declared, mask=mask)
    frame = diffraction.read_frame(master, 2)
    assert frame[0, 0] == -1 and frame[1, 2] == -1 and frame[2, 3] == 60000
    assert (diffraction.read_frame(master, 1) == -1).sum() == 1


def test_frames_listed_by_file_are_counted_through(tmp_path):
    with h5py.File(tmp_path / "x.h5", "w") as f:
        for i, n in enumerate((2, 3), 1):
            f[f"entry/data/data_{i:06d}"] = np.full((n, 2, 2), i, dtype=np.uint16)
    assert diffraction.read_frame(tmp_path / "x.h5", 2)[0, 0] == 1
    assert diffraction.read_frame(tmp_path / "x.h5", 3)[0, 0] == 2
    with pytest.raises(IndexError):
        diffraction.read_frame(tmp_path / "x.h5", 6)


def test_a_block_keeps_its_largest_count_and_a_spot_its_place():
    frame = np.zeros((10, 21), dtype=np.int32)
    frame[6, 17] = 90  # beside pixels that were not measured
    frame[6, 16] = -1
    frame[0:4, 0:4] = -1
    picture = diffraction.shrink(frame, width=6)
    assert picture.block == 4 and picture.counts.shape == (3, 6)
    assert picture.counts[1, 4] == 90 and picture.counts[0, 0] == -1
    x, y = picture.fraction(17.5, 6.5)  # the pixel's centre, as mxi counts
    assert (int(x * 6), int(y * 3)) == (4, 1)


def test_spots_are_dark_the_background_light_and_gaps_an_even_grey():
    counts = np.random.default_rng(1).poisson(3, (100, 100))
    counts[50, 50], counts[:, 20] = 500, -1
    grey = diffraction.grey(counts)
    assert grey[50, 50] == 0 and (grey[:, 20] == diffraction.GAP).all()
    assert np.median(grey[counts >= 0]) > 240
    assert (diffraction.grey(np.full((3, 3), -1)) == diffraction.GAP).all()
    assert (diffraction.grey(np.zeros((3, 3), dtype=int)) == 255).all()


def test_the_png_holds_the_picture(tmp_path):
    picture = np.arange(12, dtype=np.uint8).reshape(3, 4)
    data = diffraction.write_png(tmp_path / "a.png", picture).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    at, parts = 8, {}
    while at < len(data):
        (size,), kind = struct.unpack(">I", data[at : at + 4]), data[at + 4 : at + 8]
        parts[kind] = data[at + 8 : at + 8 + size]
        (crc,) = struct.unpack(">I", data[at + 8 + size : at + 12 + size])
        assert crc == zlib.crc32(kind + parts[kind])
        at += 12 + size
    assert struct.unpack(">IIBBBBB", parts[b"IHDR"]) == (4, 3, 8, 0, 0, 0, 0)
    rows = np.frombuffer(zlib.decompress(parts[b"IDAT"]), np.uint8).reshape(3, 5)
    assert (rows[:, 0] == 0).all() and (rows[:, 1:] == picture).all()


def _panel(**changed) -> Panel:
    given = {"wavelength": 1.0, "distance": 200.0, "centre": (520.0, 500.0)}
    return Panel(**(given | {"pixel": (0.3, 0.3), "tilt": 0.0} | changed))


def test_rings_are_where_bragg_s_law_puts_them_and_only_on_the_picture():
    picture = Picture(np.zeros((1000, 1000)), 1)
    rings = diffraction.rings(picture, _panel())
    assert [r["label"] for r in rings] == ["8 Å", "4 Å", "3 Å", "2 Å", "1.5 Å"]
    assert all(r["centre"] == [0.52, 0.5] for r in rings)
    expected = 200 * math.tan(2 * math.asin(1 / 4)) / 0.3 / 1000
    assert rings[3]["radius"] == pytest.approx(expected, abs=1e-4)
    # With the beam off the detector, no ring that falls short of it
    off = diffraction.rings(picture, _panel(centre=(-300.0, 500.0)))
    assert "4 Å" not in [r["label"] for r in off] and off[0]["centre"][0] == -0.3
    assert diffraction.rings(picture, _panel(tilt=10.0)) == []


def _rflx(path, xyz, flags, strength, *, turned=0.0):
    c, s = math.cos(math.radians(turned)), math.sin(math.radians(turned))
    with h5py.File(path, "w") as f:
        f["reflections/0/xyzobs.px.value"] = np.array(xyz, dtype=float)
        f["reflections/0/flags"] = np.array(flags)
        f["reflections/0/intensity.sum.value"] = np.array(strength, dtype=float)
        beam = f.create_group("experiments/beam/0").attrs
        beam["wavelength"], beam["direction"] = 1.0, [0.0, 0.0, 1.0]
        panel = f.create_group("experiments/detector/0/panels/0").attrs
        fast, slow = np.array([c, 0, s]), np.array([0, -1.0, 0])
        panel["fast_axis"], panel["slow_axis"], panel["pixel_size"] = fast, slow, [0.1, 0.1]
        panel["origin"] = np.array([0, 0, -200.0]) - 30 * fast - 20 * slow
    return path


def test_the_detector_is_read_from_mxi_s_own_model(tmp_path):
    panel = diffraction.read_panel(_rflx(tmp_path / "a.rflx", [[0, 0, 0]], [0], [1]))
    assert panel.centre == pytest.approx((300, 200)) and panel.distance == pytest.approx(200)
    assert panel.tilt == pytest.approx(0)
    turned = diffraction.read_panel(_rflx(tmp_path / "b.rflx", [[0, 0, 0]], [0], [1], turned=15))
    assert turned.tilt == pytest.approx(15) and turned.centre == pytest.approx((300, 200))


def test_an_image_s_spots_are_marked_x_then_y_in_their_groups(tmp_path):
    spots = [[50, 20, 1.5], [10, 90, 1.2], [70, 70, 1.9], [30, 30, 0.5], [np.nan, 1, 1.5]]
    path = _rflx(tmp_path / "a.rflx", spots, [4, 0, 4, 4, 0], [5, 9, 7, 99, 1])
    picture = Picture(np.zeros((50, 100)), 2)  # of a frame 200 wide and 100 high
    groups, found = diffraction.marks(picture, path, 2, indexed=True, most=10)
    assert found == 3 and groups == [
        {"label": "Indexed", "points": [[0.25, 0.2], [0.35, 0.7]]},
        {"label": "Not indexed", "points": [[0.05, 0.9]]},
    ]
    groups, found = diffraction.marks(picture, path, 2, indexed=False, most=2)
    assert found == 3 and groups == [{"label": "Spots", "points": [[0.05, 0.9], [0.35, 0.7]]}]
    assert diffraction.marks(picture, path, 9, indexed=True, most=2) == ([], 0)
