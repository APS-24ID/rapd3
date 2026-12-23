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
