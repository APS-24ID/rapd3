"""The mxi wrapper: mxi's command line, its summary, its version and how it fails.

mxi runs as one program per step (`mxi process` itself runs them in turn), each
reading the file the step before wrote. Every step records its figures and
tables in the `summary` group of the .rflx it writes, which is what this reads:
never the printed tables (rapd3-phase1-plan.md section 3.5). It knows nothing of
jobs, the hub or the six questions, and starts mxi only through the runner.
"""

import math
import re
from pathlib import Path
from typing import Any, ClassVar

import h5py
import hdf5plugin  # noqa: F401  (registers the filters mxi's files are written with)
import numpy as np

from rapd3.benchmark.chain import failure_reason
from rapd3.runner.programs import Runner, probe_version

MINIMUM = (1, 3, 5)

# What each step reads and writes, as `mxi process` chains them.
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

_VERSION = re.compile(r"^mxi (\d+)\.(\d+)\.(\d+)")


class MxiError(Exception):
    """A step of mxi stopped: which, with the reason mxi gave and its exit status."""

    def __init__(self, step: str, reason: str, returncode: int | None):
        super().__init__(f"mxi {step}: {reason}")
        self.step = step
        self.reason = reason
        self.returncode = returncode

    @property
    def crashed(self) -> bool:
        """Killed by a signal rather than stopping with its own message."""
        return self.returncode is not None and self.returncode < 0


def parse_version(text: str) -> str | None:
    m = _VERSION.match(text.strip())
    return ".".join(m.groups()) if m else None


def version_tuple(version: str | None) -> tuple[int, ...] | None:
    return tuple(int(p) for p in version.split(".")) if version else None


class Mxi:
    program: ClassVar[str] = "mxi"
    minimum: ClassVar[str] = ".".join(map(str, MINIMUM))
    uses_gpu: ClassVar[bool] = True

    def __init__(self, runner: Runner, *, threads: int = 0, executable: str = "mxi"):
        self.runner = runner
        self.threads = threads
        self.executable = executable
        self.version = runner.version(self.program, lambda _p: self.probe(executable))

    @staticmethod
    def probe(executable: str = "mxi") -> str | None:
        return probe_version([executable, "--version"], parse_version)

    def check_version(self) -> str | None:
        """Why this mxi cannot be used, or None."""
        found = version_tuple(self.version)
        if found is None:
            return "mxi did not report its version"
        if found < MINIMUM:
            return f"mxi {self.version} is older than {'.'.join(map(str, MINIMUM))}"
        return None

    def _step(self, step: str, args: list[str], output: str, *, log: str | None = None) -> Path:
        """One step. Its log is mxi_<step>.log, or for an output other than the
        step's own, mxi_<step>.<output's stem>.log, so steps run per wedge keep each."""
        command = [self.executable, step, *args, "-j", str(self.threads)]
        name = f"mxi_{step}.log"
        if log and log != OUTPUTS.get(step):
            name = f"mxi_{step}.{Path(log).stem}.log"
        call = self.runner.run(command, log_name=name, version=self.version)
        if not call.ok:
            text = Path(call.log).read_text(errors="replace")
            raise MxiError(step, failure_reason(text) or "no reason given", call.returncode)
        path = self.runner.workdir / output
        if not path.exists():
            raise MxiError(step, f"finished but wrote no {output}", call.returncode)
        return path

    # The steps, in `mxi process`'s order.

    def import_(
        self, master: Path, first: int, last: int, *, output: str = OUTPUTS["import"]
    ) -> Path:
        """An .rflx, or with an .expt `output` the experiment list as JSON, which a
        pipeline may edit (as `mxi-characterise` sets each wedge's angles)."""
        args = [str(master), "--image-range", f"{first},{last}"]
        if output != OUTPUTS["import"]:
            args += ["-o", output]
        return self._step("import", args, output)

    def find(self, imported: Path, *, gpu: bool, output: str = OUTPUTS["find"]) -> Path:
        args = [imported.name, *(["--gpu"] if gpu else [])]
        if output != OUTPUTS["find"]:
            args += ["-o", output]
        return self._step("find", args, output, log=output)

    def index(
        self,
        strong: Path,
        *,
        cell: list[float] | None = None,
        space_group: str | None = None,
        max_cell: float | None = None,
        output: str = OUTPUTS["index"],
    ) -> Path:
        args = [strong.name]
        if max_cell is not None:
            args += ["--max-cell", f"{max_cell:g}"]
        if cell:
            args += ["--unit-cell", ",".join(f"{v:g}" for v in cell)]
            if space_group:
                args += ["--space-group", space_group]
        if output != OUTPUTS["index"]:
            args += ["-o", output]
        return self._step("index", args, output, log=output)

    def refine(self, indexed: Path) -> Path:
        return self._step("refine", [indexed.name], OUTPUTS["refine"])

    def integrate(self, refined: Path, *, gpu: bool) -> Path:
        return self._step(
            "integrate", [refined.name, *(["--gpu"] if gpu else [])], OUTPUTS["integrate"]
        )

    def symmetry(self, integrated: Path) -> Path:
        return self._step("symmetry", [integrated.name], OUTPUTS["symmetry"])

    def scale(
        self,
        symmetrized: Path,
        *,
        d_min: float | None = None,
        d_min_auto: bool = False,
        cc_half_limit: float = 0.3,
        space_group: str | None = None,
        anomalous: bool = False,
    ) -> Path:
        args = [symmetrized.name]
        if d_min is not None:
            args += ["--d-min", f"{d_min:g}"]
        elif d_min_auto:
            args += ["--d-min-auto", "--cc-half-limit", f"{cc_half_limit:g}"]
        if space_group:
            args += ["--space-group", space_group]
        if anomalous:
            args.append("--anomalous")
        return self._step("scale", args, OUTPUTS["scale"])

    def export(self, scaled: Path) -> Path:
        """The unmerged, scaled, multi-record MTZ."""
        return self._step("export", [scaled.name], OUTPUTS["export"])

    def merge(
        self,
        scaled: Path,
        *,
        d_min: float | None = None,
        free_fraction: float = 0.05,
        output: str = "merged.mtz",
    ) -> Path:
        """The merged MTZ, with French and Wilson amplitudes and FreeR_flag."""
        args = [scaled.name, "-o", output, "--free-fraction", f"{free_fraction:g}"]
        if d_min is not None:
            args += ["--d-min", f"{d_min:g}"]
        return self._step("merge", args, output)


def read_summary(rflx: Path) -> list[dict[str, Any]]:
    """Every step's figures and tables from an .rflx, as plain Python values.

    mxi writes a tree of groups typed by `__type__`: a dict names its keys in
    `__keys__`, each an attribute, a dataset or a group; a list has `__len__`
    children named 0, 1, .... A table is a dict with `columns`. NaN becomes None.
    """
    with h5py.File(rflx, "r") as f:
        if "summary" not in f:
            return []
        return _decode(f["summary"]).get("steps", [])


def _decode(node) -> Any:
    kind = node.attrs.get("__type__")
    if kind == "list":
        return [
            _decode(node[str(i)]) if str(i) in node else None
            for i in range(int(node.attrs["__len__"]))
        ]
    out = {}
    for key in node.attrs.get("__keys__", []):
        key = key.decode() if isinstance(key, bytes) else str(key)
        if key in node:
            child = node[key]
            out[key] = _decode(child) if isinstance(child, h5py.Group) else _plain(child[()])
        elif key in node.attrs:
            out[key] = _plain(node.attrs[key])
        else:
            out[key] = None
    return out


def _plain(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return (
            [_plain(v) for v in value.tolist()]
            if value.dtype != object
            else [_plain(v) for v in value]
        )
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, bytes):
        return value.decode()
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


# DIALS's reflection flags, which mxi keeps.
SCALED = 1 << 26
OUTLIER_IN_SCALING = 1 << 23


def read_by_image(rflx: Path, *, points: int = 360) -> list[dict[str, Any]]:
    """Scaling's figures image by image, a sweep at a time, from a scaled .rflx.

    For each sweep: the image numbers, and over the reflections scaled there and
    not rejected as outliers, the mean inverse scale and the mean I/σ(I). A long
    sweep is binned to at most `points` points, as mxi's own report does by the
    degree; `image` is then each bin's middle.
    """
    with h5py.File(rflx, "r") as f:
        if "reflections/0" not in f or "experiments/experiment" not in f:
            return []
        r = f["reflections/0"]
        needed = ("id", "flags", "xyzobs.px.value", "inverse_scale_factor")
        if any(k not in r for k in needed) or "intensity.scale.value" not in r:
            return []
        ids = r["id"][()]
        flags = r["flags"][()]
        z = r["xyzobs.px.value"][:, 2]
        inv = r["inverse_scale_factor"][()]
        i = r["intensity.scale.value"][()]
        var = r["intensity.scale.variance"][()]
        scans = {}
        experiments = f["experiments/experiment"]
        for e in range(int(experiments.attrs["__len__"])):
            scan = experiments[str(e)].attrs.get("scan")
            if scan is None or isinstance(scan, h5py.Empty):
                continue
            first, last = f[f"experiments/scan/{int(scan)}"].attrs["image_range"]
            scans[e] = (int(scan), int(first), int(last))
    keep = ((flags & SCALED) > 0) & ((flags & OUTLIER_IN_SCALING) == 0) & (var > 0) & (inv > 0)
    keep &= np.isfinite(i) & np.isfinite(z)
    out = []
    for scan in sorted({s for s, _, _ in scans.values()}):
        experiment_ids = [e for e, (s, _, _) in scans.items() if s == scan]
        first, last = next((a, b) for s, a, b in scans.values() if s == scan)
        sel = keep & np.isin(ids, experiment_ids)
        if not sel.any():
            continue
        n = last - first + 1
        width = max(1, math.ceil(n / points))
        index = np.clip(np.floor(z[sel]).astype(int) // width, 0, (n - 1) // width)
        bins = (n - 1) // width + 1
        count = np.bincount(index, minlength=bins)
        scale = np.bincount(index, weights=inv[sel], minlength=bins)
        isigma = np.bincount(index, weights=i[sel] / np.sqrt(var[sel]), minlength=bins)
        has = count > 0
        middle = first + np.arange(bins) * width + (min(width, n) - 1) / 2
        out.append(
            {
                "sweep": scan,
                "image": [round(float(x), 1) for x in middle[has]],
                "inverse_scale": [round(float(x), 4) for x in (scale[has] / count[has])],
                "i_over_sigma": [round(float(x), 3) for x in (isigma[has] / count[has])],
                "reflections": [int(x) for x in count[has]],
            }
        )
    return out
