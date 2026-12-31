"""A stand-in for mxi's import, find and index, as `mxi-characterise` runs them.

import writes the experiment list as JSON, its angles from the master's omega;
find writes FAKE_SPOTS spots on each image of the wedge it is given (a number, or
one per image, comma separated, counted from image 1), with mxi's table of them by
resolution and the ice rings FAKE_ICE (JSON: output file name to a list, Å); index
writes them back with a fraction flagged indexed (FAKE_INDEXED, JSON: output file name
to fraction, 0.99 for any other) and mxi's summary with the cell FAKE_CELL. FAKE_INDEX_FAIL names
outputs whose index stops with mxi's own message; FAKE_MXI_CRASH=<step> kills one.
"""

import json
import os
import signal
import sys
from pathlib import Path

import h5py
import numpy as np

INDEXED = 1 << 2
THAUMATIN = [57.70, 57.66, 149.80, 89.88, 89.96, 90.03]


def _option(args: list[str], name: str, default=None):
    return args[args.index(name) + 1] if name in args else default


def _write_summary(group: h5py.Group, value) -> None:
    """mxi's own encoding of a summary tree, as `read_summary` reads it."""
    if isinstance(value, list) and value and isinstance(value[0], dict):
        group.attrs["__type__"] = "list"
        group.attrs["__len__"] = len(value)
        for i, item in enumerate(value):
            _write_summary(group.create_group(str(i)), item)
        return
    group.attrs["__type__"] = "dict"
    group.attrs["__keys__"] = list(value)
    for key, item in value.items():
        if isinstance(item, dict) or (
            isinstance(item, list) and item and isinstance(item[0], dict)
        ):
            _write_summary(group.create_group(key), item)
        elif isinstance(item, list):
            words = item and isinstance(item[0], str)
            group[key] = np.array(item, dtype=h5py.string_dtype() if words else None)
        else:
            group.attrs[key] = item


def _write_rflx(path: Path, z: np.ndarray, flags: np.ndarray, steps: list[dict], beam=10) -> None:
    """Every spot at pixel 10, 10, on a detector of 10 mm pixels 100 mm away that the beam
    meets at pixel `beam`, 10."""
    with h5py.File(path, "w") as f:
        source = f.create_group("experiments/beam/0").attrs
        source["wavelength"], source["direction"] = 1.0, [0.0, 0.0, 1.0]
        panel = f.create_group("experiments/detector/0/panels/0").attrs
        panel["fast_axis"], panel["slow_axis"] = [1.0, 0.0, 0.0], [0.0, -1.0, 0.0]
        panel["origin"], panel["pixel_size"] = [-10.0 * beam, 100.0, -100.0], [10.0, 10.0]
        f["reflections/0/xyzobs.px.value"] = np.column_stack([z * 0 + 10, z * 0 + 10, z])
        f["reflections/0/flags"] = flags
        _write_summary(f.create_group("summary"), {"steps": steps})


def do_import(args: list[str]) -> None:
    master = args[0]
    first, last = (int(x) for x in _option(args, "--image-range").split(","))
    with h5py.File(master, "r") as f:
        omega = list(f["entry/sample/transformations/omega"][()])
    if len(omega) == 1:
        print("mxi import: no goniometer axis moves: not a rotation scan")
        sys.exit(2)
    n = last - first + 1
    out = {
        "__id__": "ExperimentList",
        "experiment": [{"__id__": "Experiment", "identifier": "x", "imageset": 0, "scan": 0}],
        "imageset": [
            {
                "__id__": "ImageSequence",
                "template": master,
                "single_file_indices": list(range(first - 1, last)),
            }
        ],
        "scan": [
            {
                "batch_offset": 0,
                "image_range": [first, last],
                "valid_image_ranges": {},
                "properties": {
                    "epochs": [0.05 * i for i in range(n)],
                    "exposure_time": [0.05] * n,
                    "oscillation": [float(o) for o in omega[first - 1 : last]],
                },
            }
        ],
    }
    Path(_option(args, "-o", "imported.rflx")).write_text(json.dumps(out))


def do_find(args: list[str]) -> None:
    listing = json.loads(Path(args[0]).read_text())
    first, last = listing["scan"][0]["image_range"]
    oscillation = listing["scan"][0]["properties"]["oscillation"]
    assert len(oscillation) == last - first + 2, "each wedge carries its width"
    counts = [int(x) for x in os.environ.get("FAKE_SPOTS", "100").split(",")]
    z = []
    for n in range(first, last + 1):
        spots = counts[n - 1] if len(counts) > 1 else counts[0]
        z += [n - 0.5] * spots
    z = np.array(z, dtype=float)
    out = _option(args, "-o", "strong.rflx")
    edges = (0.025 * np.arange(1, 21)) ** -0.5  # Å, of 20 shells of equal steps in 1/d²
    step = {
        "program": "mxi_find",
        "spots": len(z),
        "spots_by_resolution": {
            "columns": ["d_max", "d_min", "spots"],
            "d_max": [0.0, *edges[:-1]],  # as mxi writes that the first has none
            "d_min": list(edges),
            "spots": [len(z) // 20] * 20,
        },
        "ice_rings": json.loads(os.environ.get("FAKE_ICE", "{}")).get(out, []),
    }
    _write_rflx(Path(out), z, np.zeros(len(z), dtype=np.int64), [step])


def do_index(args: list[str]) -> int:
    out = _option(args, "-o", "indexed.rflx")
    if out in os.environ.get("FAKE_INDEX_FAIL", "").split(","):
        print("mxi index: no lattice found in 12 spots")
        return 3
    with h5py.File(args[0], "r") as f:
        z = f["reflections/0/xyzobs.px.value"][:, 2]
    fraction = json.loads(os.environ.get("FAKE_INDEXED", "{}")).get(out, 0.99)
    flags = np.zeros(len(z), dtype=np.int64)
    flags[: int(round(fraction * len(z)))] = INDEXED
    cell = json.loads(os.environ.get("FAKE_CELL", json.dumps(THAUMATIN)))
    step = {
        "program": "mxi_index",
        "cell": cell,
        "indexed": int((flags > 0).sum()),
        "indexed_fraction": float((flags > 0).mean()) if len(z) else 0.0,
        "reflections": int(len(z)),
        "d_min": 2.01,
    }
    _write_rflx(Path(out), z, flags, [step], beam=11)  # as if refined
    return 0


def main(args: list[str]) -> int:
    if args == ["--version"]:
        print(f"mxi {os.environ.get('FAKE_MXI_VERSION', '1.3.6')}")
        return 0
    step = args[0]
    with open("calls.txt", "a") as f:
        f.write(" ".join(args) + "\n")
    if os.environ.get("FAKE_MXI_CRASH") == step:
        os.kill(os.getpid(), signal.SIGSEGV)
    if step == "import":
        do_import(args[1:])
    elif step == "find":
        do_find(args[1:])
    elif step == "index":
        return do_index(args[1:])
    else:
        print(f"mxi {step}: not faked")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
