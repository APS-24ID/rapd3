"""The chain run as a plain script: mxi process, mxi merge, then DIMPLE.

Each program runs in its own folder under the scratch area, with its output
kept in a log beside it. Nothing here needs the hub.
"""

import re
import shutil
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from rapd3.benchmark.dataset import Dataset
from rapd3.benchmark.hashing import HashResult, hash_files
from rapd3.runner.programs import program_env

# One row of the table `mxi process --timing` prints at the end, for example
# "  mxi integrate   16.445 s  29.5%  peak   4552 MB".
_MXI_TIMING = re.compile(r"^\s*mxi (\w+)\s+([\d.]+) s\s+[\d.]+%\s+peak\s+(\d+) MB\s*$")
_MXI_BUILD = re.compile(r"^mxi \S+ \((?P<build>[^)]*)\)")


@dataclass
class Step:
    name: str
    command: list[str]
    seconds: float | None = None
    returncode: int | None = None
    log: str | None = None
    skipped: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.skipped is None and self.returncode == 0


@dataclass
class Run:
    """One pass of the chain over one dataset, in one mode."""

    mode: str
    repeat: int
    folder: str
    steps: list[Step] = field(default_factory=list)
    mxi_steps: dict[str, dict[str, float]] = field(default_factory=dict)
    mxi_build: str | None = None
    free_r: dict | None = None
    dimple: dict | None = None
    hash_alongside: dict | None = None

    def step(self, name: str) -> Step | None:
        return next((s for s in self.steps if s.name == name), None)

    @property
    def mxi_result_s(self) -> float | None:
        """From the start of mxi process to a merged MTZ: what the 30 s target times."""
        process, merge = self.step("mxi process"), self.step("mxi merge")
        if process and merge and process.ok and merge.ok:
            return process.seconds + merge.seconds
        return None

    @property
    def outside_steps_s(self) -> float | None:
        """mxi process's time not in any step's own: starting each step's program.

        `mxi process` runs each step as a program of its own, so each pays a start.
        """
        process = self.step("mxi process")
        if not (process and process.ok and self.mxi_steps):
            return None
        inside = sum(s["seconds"] for s in self.mxi_steps.values())
        return round(max(0.0, process.seconds - inside), 3)

    @property
    def chain_s(self) -> float | None:
        dimple = self.step("dimple")
        if self.mxi_result_s is None or dimple is None or not dimple.ok:
            return None
        return self.mxi_result_s + dimple.seconds

    def to_dict(self) -> dict:
        d = asdict(self)
        d["mxi_result_s"] = self.mxi_result_s
        d["chain_s"] = self.chain_s
        d["outside_steps_s"] = self.outside_steps_s
        return d


def run_chain(
    dataset: Dataset,
    folder: Path,
    *,
    mode: str,
    repeat: int,
    threads: int = 0,
    model: Path | None = None,
    hash_alongside: bool = False,
) -> Run:
    folder.mkdir(parents=True, exist_ok=False)
    run = Run(mode=mode, repeat=repeat, folder=str(folder))

    process_cmd = ["mxi", "process", str(dataset.master), "--timing", "-j", str(threads)]
    if mode == "gpu":
        process_cmd.append("--gpu")

    hasher = _Background(lambda: hash_files(dataset.files)) if hash_alongside else None
    process = _run(run, "mxi process", process_cmd, folder)
    if hasher:
        run.hash_alongside = hasher.join()
    if process.log:
        text = Path(process.log).read_text(errors="replace")
        run.mxi_steps = parse_mxi_timing(text)
        run.mxi_build = parse_mxi_build(text)
    if not process.ok:
        return run

    merge = _run(run, "mxi merge", ["mxi", "merge", "scaled.rflx", "-o", "merged.mtz"], folder)
    if not merge.ok:
        return run
    run.free_r = check_free_r(folder / "merged.mtz")

    dimple_cmd = ["dimple", "merged.mtz", str(model) if model else "MODEL", "dimple"]
    if model is None:
        run.steps.append(Step("dimple", dimple_cmd, skipped="no model given (--model)"))
    elif shutil.which("dimple") is None:
        run.steps.append(Step("dimple", dimple_cmd, skipped="dimple not found on PATH"))
    else:
        dimple = _run(run, "dimple", dimple_cmd, folder)
        if dimple.log:
            run.dimple = parse_dimple(Path(dimple.log).read_text(errors="replace"))
    return run


def parse_mxi_timing(text: str) -> dict[str, dict[str, float]]:
    """Each step's time and peak memory from `mxi process --timing`'s table."""
    steps = {}
    for line in text.splitlines():
        m = _MXI_TIMING.match(line)
        if m:
            steps[m.group(1)] = {"seconds": float(m.group(2)), "peak_mb": float(m.group(3))}
    return steps


def parse_mxi_build(text: str) -> str | None:
    """How mxi was built, from its first line, e.g. "Metal, AppleClang 17.0"."""
    for line in text.splitlines():
        m = _MXI_BUILD.match(line.strip())
        if m:
            return m.group("build")
    return None


def check_free_r(mtz: Path) -> dict:
    """Whether the merged MTZ has free-R flags, and the share in the test set.

    Decision 31: gemmi adds the flags where `mxi merge` writes none. This
    first version only reports; DIMPLE adds its own flags if they are missing.
    """
    try:
        import gemmi
    except ImportError:
        return {"checked": False, "reason": "gemmi not installed"}
    try:
        data = gemmi.read_mtz_file(str(mtz))
    except (RuntimeError, OSError) as error:
        return {"checked": False, "reason": f"could not read {mtz.name}: {error}"}
    column = next((c for c in data.columns if c.label in ("FreeR_flag", "FREE", "FreeRflag")), None)
    if column is None:
        return {"checked": True, "present": False}
    values = column.array
    total = len(values)
    test = int((values == 0).sum()) if total else 0
    return {
        "checked": True,
        "present": True,
        "label": column.label,
        "reflections": total,
        "test_fraction": round(test / total, 4) if total else None,
    }


def parse_dimple(text: str) -> dict:
    """The lines of DIMPLE's output that name R and R-free, kept as written."""
    lines = [ln.strip() for ln in text.splitlines() if re.search(r"R-?free", ln, re.I)]
    return {"r_free_lines": lines[-3:]}


def failure_reason(text: str) -> str | None:
    """The line where a program says why it failed.

    mxi ends a failed step with "mxi <step>: <why>"; `mxi process` then adds
    "mxi process: stopped at ...", which names the step but not the cause, so
    the step's own line is preferred. Otherwise the last line that is not blank.
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    said = [ln for ln in lines if re.match(r"^mxi \w+: ", ln)]
    causes = [ln for ln in said if not ln.startswith("mxi process: ")]
    if causes:
        return causes[-1]
    if said:
        return said[-1]
    return lines[-1] if lines else None


def _run(run: Run, name: str, command: list[str], folder: Path) -> Step:
    log = folder / f"{name.replace(' ', '_')}.log"
    step = Step(name, command, log=str(log))
    start = time.perf_counter()
    try:
        with log.open("w") as out:
            done = subprocess.run(
                command,
                cwd=folder,
                stdout=out,
                stderr=subprocess.STDOUT,
                env=program_env(),
                check=False,
            )
        step.returncode = done.returncode
        if done.returncode != 0:
            step.error = failure_reason(log.read_text(errors="replace"))
    except FileNotFoundError:
        step.skipped = f"{command[0]} not found on PATH"
    step.seconds = round(time.perf_counter() - start, 3)
    run.steps.append(step)
    return step


class _Background:
    """Hash in a thread while a program runs, as the worker will (decision 33)."""

    def __init__(self, work):
        self._result: HashResult | None = None
        self._thread = threading.Thread(target=self._go, args=(work,), daemon=True)
        self._thread.start()

    def _go(self, work):
        self._result = work()

    def join(self) -> dict:
        self._thread.join()
        r = self._result
        return {"seconds": round(r.seconds, 3), "mb_per_s": round(r.mb_per_s, 1)} if r else {}
