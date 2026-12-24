import os
import stat
import sys
from pathlib import Path

import h5py
import numpy as np
import pytest

DATA = Path(__file__).with_name("data")


@pytest.fixture
def fake_mxi(tmp_path, monkeypatch):
    """The stand-in mxi first on the PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "mxi"
    script.write_text(
        f"#!{sys.executable}\nimport runpy, sys\n"
        f"sys.argv[0] = {str(DATA / 'fake_mxi.py')!r}\n"
        f"runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    for name in (
        "FAKE_MXI_FAIL",
        "FAKE_MXI_MESSAGE",
        "FAKE_MXI_CRASH",
        "FAKE_MXI_SPOTS",
        "FAKE_MXI_VERSION",
    ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.fixture
def master(tmp_path) -> Path:
    """A small NXmx master with one data file, and the detector's pixel size."""
    return make_master(tmp_path / "data", np.uint16)


@pytest.fixture(name="make_master")
def make_master_fixture():
    """`make_master` itself, for a master of another data type."""
    return make_master


def make_master(folder: Path, dtype, said=None) -> Path:
    """An NXmx master over one data file of 5 frames of `dtype`.

    With `said`, its virtual dataset is of that type instead, and reaches the frames
    through the master's own links, as an EIGER's master may.
    """
    folder.mkdir()
    with h5py.File(folder / "x_000001.h5", "w") as f:
        f["data"] = np.zeros((5, 4, 4), dtype=dtype)
    path = folder / "x_master.h5"
    with h5py.File(path, "w") as f:
        f["entry/data/data_000001"] = h5py.ExternalLink("x_000001.h5", "/data")
        layout = h5py.VirtualLayout(shape=(5, 4, 4), dtype=said or dtype)
        source = (".", "/entry/data/data_000001") if said else ("x_000001.h5", "data")
        layout[:] = h5py.VirtualSource(*source, shape=(5, 4, 4))
        f["entry/data"].create_virtual_dataset("data", layout)
        det = f.create_group("entry/instrument/detector")
        for key in ("x_pixel_size", "y_pixel_size"):
            det[key] = 75e-6
            det[key].attrs["units"] = "m"
    return path


REDUCTIONS = (
    *("xds_par", "pointless", "aimless", "ctruncate", "freerflag", "xia2", "process"),
    *(f"dials.{step}" for step in ("version", "import", "find_spots", "index", "refine")),
    *(f"dials.{step}" for step in ("integrate", "symmetry", "scale", "estimate_resolution")),
    *("dials.merge", "dials.export"),
)


@pytest.fixture
def fake_reductions(tmp_path, monkeypatch):
    """The stand-ins for the compared integrations first on the PATH, XDS's plug-in beside
    it; `fake_reductions("blank")` chooses what goes wrong."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in REDUCTIONS:
        script = bin_dir / name
        script.write_text(
            f"#!{sys.executable}\nimport runpy, sys\n"
            f"sys.argv[0] = {name!r}\n"
            f"found = runpy.run_path({str(DATA / 'fake_reductions.py')!r})\n"
            f"sys.exit(found[{name!r}]())\n"
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
    (bin_dir / "durin-plugin.so").touch()
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CCP4", str(tmp_path))
    for name in ("FAKE_REDUCTION", "RAPD3_XDS_PLUGIN"):
        monkeypatch.delenv(name, raising=False)
    return lambda mode: monkeypatch.setenv("FAKE_REDUCTION", mode)


@pytest.fixture
def nxmx(tmp_path) -> Path:
    """A master with the whole geometry, as an NE-CAT EIGER's has, named `.nxs`: a tilt of
    nothing, 200 mm away, the beam at (2.0, 2.5) px, images of 0.2° from 10°."""
    path = make_master(tmp_path / "data", np.uint16)
    out = path.with_name("x_1.nxs")
    path.rename(out)
    with h5py.File(out, "r+") as f:
        det = f["entry/instrument/detector"]
        det["sensor_material"], det["sensor_thickness"] = "Si", 4.5e-4
        det["sensor_thickness"].attrs["units"] = "m"
        det["saturation_value"] = 30000
        mask = np.zeros((4, 4), dtype=np.uint32)
        mask[:, 1] = 1
        det["pixel_mask"] = mask
        moves = f.create_group("entry/instrument/detector/transformations")
        moves["det_z"] = [200.0]
        moves["det_z"].attrs.update(
            transformation_type="translation", units="mm", vector=[0, 0, 1.0], depends_on="."
        )
        module = det.create_group("module")
        where = "/entry/instrument/detector/transformations/det_z"
        module["module_offset"] = 0.0
        module["module_offset"].attrs.update(
            transformation_type="translation",
            units="mm",
            vector=[0, 0, 1.0],
            offset=[2.0 * 0.075, 2.5 * 0.075, 0],
            offset_units="mm",
            depends_on=where,
        )
        for name, vector in (("fast", [-1.0, 0, 0]), ("slow", [0, -1.0, 0])):
            ds = module.create_dataset(f"{name}_pixel_direction", data=7.5e-5)
            ds.attrs.update(
                transformation_type="translation", units="m", vector=vector, depends_on=where
            )
        f["entry/instrument/beam/incident_wavelength"] = 0.97918
        omega = f.create_dataset("entry/sample/transformations/omega", data=10 + 0.2 * np.arange(5))
        omega.attrs.update(
            transformation_type="rotation", units="deg", vector=[-1.0, 0, 0], depends_on="."
        )
    return out
