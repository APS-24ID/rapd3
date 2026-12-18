"""What a cold start costs: the time mxi spends before its frames' work.

A worker that knows a dataset is coming (`anticipated`) could start mxi and set
up its GPU before the first frame exists (rapd3-redis-signalling.md section 16).
This measures what that could save. `mxi find` runs, each in a fresh process as
`mxi process` runs it, on the dataset's first N frames and on its first 2N:

- the first run starts with an empty CUDA kernel cache, so a GPU whose kernels
  are compiled on first use pays for it here, as a newly set-up machine would;
- the later runs are warm: caches filled, but still a new process each time;
- twice the warm time on N frames, less the warm time on 2N, is the fixed cost
  every start pays whatever the frames: starting the program and the GPU.

A worker kept running with its GPU set up would save the fixed cost on each GPU
step, and the cold run's extra on its first. The frames are read once with
`mxi readtest` before the first run, so a cold disk cache is not counted as a
cold start; the disk's own cost is not measured, as clearing its cache needs root.
"""

import os
import statistics
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from rapd3.benchmark.chain import failure_reason
from rapd3.benchmark.dataset import Dataset
from rapd3.runner.programs import program_env


@dataclass
class Start:
    frames: int
    seconds: float
    cold: bool = False


@dataclass
class Startup:
    """The start-up runs for one mode."""

    mode: str
    frames: int
    folder: str
    starts: list[Start] = field(default_factory=list)
    error: str | None = None

    def _warm(self, frames: int) -> float | None:
        times = [s.seconds for s in self.starts if s.frames == frames and not s.cold]
        return round(statistics.median(times), 3) if times else None

    @property
    def cold_s(self) -> float | None:
        return next((s.seconds for s in self.starts if s.cold), None)

    @property
    def warm_s(self) -> float | None:
        return self._warm(self.frames)

    @property
    def warm_double_s(self) -> float | None:
        return self._warm(2 * self.frames)

    @property
    def fixed_s(self) -> float | None:
        """The cost of a start with no frames, from the warm runs on N and 2N frames."""
        if self.warm_s is None or self.warm_double_s is None:
            return None
        return round(max(0.0, 2 * self.warm_s - self.warm_double_s), 3)

    @property
    def cold_extra_s(self) -> float | None:
        """How much longer the first run took than a warm one on the same frames."""
        if self.cold_s is None or self.warm_s is None:
            return None
        return round(max(0.0, self.cold_s - self.warm_s), 3)

    def to_dict(self) -> dict:
        d = asdict(self)
        for name in ("cold_s", "warm_s", "warm_double_s", "fixed_s", "cold_extra_s"):
            d[name] = getattr(self, name)
        return d


def measure_startup(
    dataset: Dataset,
    folder: Path,
    *,
    mode: str,
    frames: int = 10,
    repeat: int = 3,
    threads: int = 0,
) -> Startup:
    folder.mkdir(parents=True, exist_ok=False)
    result = Startup(mode=mode, frames=frames, folder=str(folder))
    sizes = [frames]
    if dataset.images is None or dataset.images >= 2 * frames:
        sizes.append(2 * frames)

    for n in sizes:
        error = _call(
            ["mxi", "import", str(dataset.master), "--image-range", f"1,{n}", "-o", f"{n}.rflx"],
            folder,
            f"import_{n}",
        )[1]
        if error:
            result.error = error
            return result

    # Read the frames once, on the CPU, so the first run's extra is the start's own
    # and not the disk's.
    error = _call(
        ["mxi", "readtest", f"{sizes[-1]}.rflx", "--direct-chunk", "--frames", str(sizes[-1])],
        folder,
        "readtest",
    )[1]
    if error:
        result.error = error
        return result

    # An empty kernel cache of its own, so the first run compiles what it uses.
    env = dict(os.environ, CUDA_CACHE_PATH=str(folder / "cuda-cache"))
    plan = [(frames, True)] + [(n, False) for _ in range(repeat) for n in sizes]
    for i, (n, cold) in enumerate(plan):
        command = ["mxi", "find", f"{n}.rflx", "-j", str(threads), "-o", f"strong_{i}.rflx"]
        if mode == "gpu":
            command.append("--gpu")
        seconds, error = _call(command, folder, f"find_{i}", env)
        if error:
            result.error = error
            return result
        result.starts.append(Start(frames=n, seconds=seconds, cold=cold))
    return result


def _call(
    command: list[str], folder: Path, name: str, env: dict | None = None
) -> tuple[float, str | None]:
    log = folder / f"{name}.log"
    start = time.perf_counter()
    try:
        with log.open("w") as out:
            done = subprocess.run(
                command,
                cwd=folder,
                stdout=out,
                stderr=subprocess.STDOUT,
                env=program_env(env),
                check=False,
            )
    except FileNotFoundError:
        return 0.0, f"{command[0]} not found on PATH"
    seconds = round(time.perf_counter() - start, 3)
    if done.returncode != 0:
        why = failure_reason(log.read_text(errors="replace")) or "no reason given"
        return seconds, f"{' '.join(command[:2])} exited {done.returncode}: {why}"
    return seconds, None
