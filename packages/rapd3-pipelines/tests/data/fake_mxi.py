"""A stand-in for mxi: each step writes its output as mxi does, from recorded output.

Each .rflx holds mxi's own summary group, copied from a real run
(mxi-1.3.5-summary.h5) and cut to the steps up to the one that wrote it.
Environment: FAKE_MXI_FAIL=<step> stops that step with mxi's own message;
FAKE_MXI_MESSAGE sets that message; FAKE_MXI_CRASH=<step> kills it with a signal;
FAKE_MXI_SPOTS sets the spots found; FAKE_MXI_VERSION sets the version.
"""

import os
import signal
import sys
from pathlib import Path

ORDER = ["import", "find", "index", "refine", "integrate", "symmetry", "scale"]
OUTPUTS = {
    "import": "imported.rflx",
    "find": "strong.rflx",
    "index": "indexed.rflx",
    "refine": "refined.rflx",
    "integrate": "integrated.rflx",
    "symmetry": "symmetrized.rflx",
    "scale": "scaled.rflx",
    "export": "scaled.mtz",
}
RECORDED = Path(__file__).with_name("mxi-1.3.5-summary.h5")


def write_rflx(path: Path, upto: int) -> None:
    """The recorded summary, keeping steps 0 to `upto`."""
    import h5py

    with h5py.File(RECORDED, "r") as src, h5py.File(path, "w") as dst:
        src.copy("summary", dst)
        steps = dst["summary/steps"]
        for i in range(upto + 1, int(steps.attrs["__len__"])):
            del steps[str(i)]
        steps.attrs["__len__"] = upto + 1
        if "FAKE_MXI_SPOTS" in os.environ and upto >= 1:
            find = steps["1"]
            find.attrs["spots"] = int(os.environ["FAKE_MXI_SPOTS"])
            if "spots" in find:
                del find["spots"]


def write_mtz(path: Path, *, merged: bool) -> None:
    import gemmi
    import numpy as np

    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = gemmi.find_spacegroup_by_name("I 2 3")
    mtz.set_cell_for_all(gemmi.UnitCell(77.88, 77.88, 77.88, 90, 90, 90))
    mtz.add_dataset("x")
    if merged:
        for label, kind in (("IMEAN", "J"), ("SIGIMEAN", "Q"), ("FreeR_flag", "I")):
            mtz.add_column(label, kind)
        rows = [[1, 1, 0, 10.0, 1.0, 0.0], [2, 0, 0, 5.0, 1.0, 1.0]]
    else:
        for label, kind in (("M/ISYM", "Y"), ("BATCH", "B"), ("I", "J"), ("SIGI", "Q")):
            mtz.add_column(label, kind)
        b = gemmi.Mtz.Batch()
        b.number = 1
        b.dataset_id = 1
        mtz.batches.append(b)
        rows = [[1, 1, 0, 1, 1, 10.0, 1.0]]
    mtz.set_data(np.array(rows, dtype=np.float32))
    mtz.write_to_file(str(path))


def main(args: list[str]) -> int:
    version = os.environ.get("FAKE_MXI_VERSION", "1.3.5")
    if args == ["--version"]:
        print(f"mxi {version}")
        return 0
    step = args[0]
    with open("calls.txt", "a") as f:
        f.write(" ".join(args) + "\n")
    print(f"mxi {version} (Fake) running {step}")
    sys.stdout.flush()
    if os.environ.get("FAKE_MXI_CRASH") == step:
        os.kill(os.getpid(), signal.SIGSEGV)
    if os.environ.get("FAKE_MXI_FAIL") == step:
        print(f"mxi {step}: " + os.environ.get("FAKE_MXI_MESSAGE", "no lattice found in 12 spots"))
        print(f"mxi process: stopped at {step}")
        return 3
    if step in ORDER:
        write_rflx(Path(OUTPUTS[step]), ORDER.index(step))
    elif step == "export":
        write_mtz(Path(OUTPUTS["export"]), merged=False)
    elif step == "merge":
        write_mtz(Path(args[args.index("-o") + 1]), merged=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
