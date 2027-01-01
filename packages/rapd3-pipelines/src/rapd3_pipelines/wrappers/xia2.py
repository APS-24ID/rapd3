"""The xia2 wrapper: its command line, its files, its version and how it fails.

xia2 processes a dataset from start to end with DIALS (or XDS), in the folder it runs
in. It leaves its figures as JSON: `xia2.json`, the merging statistics, and DIALS's own
experiment file, which hold everything this reads of a finished run. While it runs, and
where it stops, there is only its log, `xia2.txt`.

It is part of CCP4 and of DIALS; from CCP4 it takes CCP4's environment.
"""

import json
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from rapd3.runner.programs import Runner
from rapd3_pipelines.wrappers.ccp4 import ccp4_environment

_VERSION = re.compile(r"XIA2 (\d+(?:\.\d+)+)")
_DIALS = re.compile(r"DIALS (\d+(?:\.\d+)+)")
_ERROR = re.compile(r"^Error: (.+?)\s*$", re.M | re.S)
_STEP = re.compile(r"^-{3,} (.+?) -{3,}$", re.M)

# The heading xia2 prints as each part starts, by the name of the step here.
STEPS = (
    ("Spotfinding", "find"),
    ("Autoindexing", "index"),
    ("Integrating", "integrate"),
    ("Preparing", "symmetry"),
    ("Scaling", "scale"),
    ("Systematic absences", "absences"),
    ("Unit cell refinement", "cell"),
)

# The errors that are the crystal's answer, not trouble with the software.
NEGATIVE = (
    (
        re.compile(r"no suitable (?:lattice|indexing solution)|no indexing solution", re.I),
        "could_not_index",
    ),
    (
        re.compile(r"no (?:strong )?(?:spots|reflections) (?:were )?found|no spots", re.I),
        "no_diffraction",
    ),
)


class Xia2Error(Exception):
    """xia2 stopped: at which step, its reason, and the contract's negative reason if
    that is what it amounts to."""

    def __init__(self, step: str, reason: str, negative: str | None, returncode: int | None):
        super().__init__(f"xia2 {step}: {reason}")
        self.step = step
        self.reason = reason
        self.negative = negative
        self.returncode = returncode


def parse_version(text: str) -> str | None:
    m = _VERSION.search(text)
    return m.group(1) if m else None


def steps_begun(text: str) -> list[str]:
    """The steps xia2 has begun, in the order it began them, each once."""
    out: list[str] = []
    for heading in _STEP.findall(text):
        for start, name in STEPS:
            if heading.startswith(start) and name not in out:
                out.append(name)
    return out


@dataclass
class Xia2Run:
    """A finished run: its folder, and the files it left there."""

    folder: Path

    def _one(self, pattern: str) -> Path | None:
        found = sorted(self.folder.glob(pattern))
        return found[0] if found else None

    @property
    def merged(self) -> Path | None:
        return self._one("DataFiles/*_free.mtz")

    @property
    def unmerged(self) -> Path | None:
        return self._one("DataFiles/*_scaled_unmerged.mtz")

    def json(self, pattern: str) -> dict:
        path = self._one(pattern)
        return json.loads(path.read_text()) if path else {}


class Xia2:
    program: ClassVar[str] = "xia2"
    minimum: ClassVar[str] = "3.8"  # the first releases of 2022, whose JSON this reads

    def __init__(self, runner: Runner, *, threads: int = 0, executable: str = "xia2"):
        self.runner = runner
        self.threads = threads
        self.executable = executable
        self.env = ccp4_environment(executable)
        self.version = runner.version(self.program, lambda _p: self.probe(executable))

    @staticmethod
    def probe(executable: str = "xia2") -> str | None:
        try:
            done = subprocess.run(
                [executable, "-version"],
                capture_output=True,
                text=True,
                timeout=120,  # its first start, before Python has cached it, is slow
                env={**os.environ, **ccp4_environment(executable)},
                stdin=subprocess.DEVNULL,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return parse_version(done.stdout + "\n" + done.stderr)

    def run(
        self,
        master: Path,
        first: int,
        last: int,
        *,
        folder: Path,
        pipeline: str = "dials",
        cc_half: float = 0.3,
        d_min: float | None = None,
        space_group: str | None = None,
        cell: list[float] | None = None,
        anomalous: bool = False,
        free_fraction: float = 0.05,
        plugin: str | None = None,
        begun: Callable[[str], None] = lambda step: None,
    ) -> Xia2Run:
        """Process the images. `begun` is told each step as it starts."""
        folder.mkdir()
        command = [
            self.executable,
            f"pipeline={pipeline}",
            f"image={master}:{first}:{last}",
            f"free_fraction={free_fraction:g}",
            f"anomalous={anomalous}",
            f"resolution.cc_half={cc_half:g}",
        ]
        if self.threads:
            command.append(f"nproc={self.threads}")
        if d_min:
            command.append(f"xia2.settings.resolution.d_min={d_min:g}")
        if space_group:
            command.append(f"xia2.settings.space_group={space_group.replace(' ', '')}")
        if cell:
            command.append(f"xia2.settings.unit_cell={','.join(f'{v:g}' for v in cell)}")
        if plugin:
            command.append(f"hdf5_plugin={plugin}")
        told: list[str] = []

        def follow() -> None:
            for step in steps_begun(self._log(folder)):
                if step not in told:
                    told.append(step)
                    begun(step)

        call = self.runner.run(
            command,
            log_name="xia2.log",
            version=self.version,
            cwd=folder,
            env=self.env,
            watch=follow,
        )
        text = self._log(folder) or Path(call.log).read_text(errors="replace")
        done = Xia2Run(folder)
        if call.ok and done.merged and done.unmerged:
            return done
        steps = steps_begun(text)
        found = _ERROR.search(text)
        reason = found.group(1).split("\n")[0] if found else "stopped without a reason"
        if call.ok and not found:
            reason = "finished but wrote no scaled reflections"
        killed = call.returncode is not None and call.returncode < 0
        negative = None if killed else next((n for p, n in NEGATIVE if p.search(text)), None)
        raise Xia2Error(steps[-1] if steps else "start", reason, negative, call.returncode)

    @staticmethod
    def _log(folder: Path) -> str:
        path = folder / "xia2.txt"
        return path.read_text(errors="replace") if path.is_file() else ""


def dials_version(text: str) -> str | None:
    """The DIALS a run used, from the head of its log."""
    found = _DIALS.search(text)
    return found.group(1) if found else None


# The figures of Xtriage's test for twinning, by its names for them.
_INTENSITY = {
    "<|L|>": "⟨|L|⟩",
    "<L^2>": "⟨L²⟩",
    "<I^2>/<I>^2": "⟨I²⟩/⟨I⟩²",
    "<|E^2-1|>": "⟨|E²−1|⟩",
}


def read_xtriage(text: str) -> dict:
    """What Xtriage, which xia2 runs on the merged data, found of twinning and ice.

    `statistics`: each figure's name, and its value for this crystal, for one not twinned
    and for a perfect twin. `verdict`: untwinned, twinned, or strange, where the
    intensities are not those of good data but no twin law is possible; None if it gave
    none it is known to give. `ice`: the ice rings (Å) where the data look wrong, None if
    it did not say.
    """
    statistics = {}
    start = text.rfind("Statistics independent of twin laws")
    for name, *values in re.findall(
        r"^\s*(<\S+>\S*)\s*:\s*([\d.]+)\s+\(untwinned: ([\d.]+)[;,] perfect twin: ([\d.]+)\)",
        text[start:] if start >= 0 else "",
        re.M,
    ):
        if name in _INTENSITY:
            statistics[_INTENSITY[name]] = [float(v) for v in values]
    said = " ".join(text[text.rfind("Final verdict") :].split()) if "Final verdict" in text else ""
    verdict = None
    if "No twinning is suspected" in said:
        verdict = "untwinned"
    elif "significantly different than is expected" in said:
        verdict = "strange" if "no twin laws possible" in said else "twinned"
    ice = None
    if found := re.search(
        r"Ice ring related problems-+\n(.*?)(?:\n\s*-{10}[A-Z]|\n={10}|\Z)", text, re.S
    ):
        rings = re.findall(r"^\s*At ([\d.]+) A (?:there|the z-score)", found.group(1), re.M)
        if rings or "No ice ring related problems detected" in found.group(1):
            ice = sorted({float(d) for d in rings}, reverse=True)
    return {
        "statistics": {k: statistics[k] for k in _INTENSITY.values() if k in statistics},
        "verdict": verdict,
        "ice": ice,
    }


def read_scaler(xia2_json: dict) -> dict:
    """What xia2's own record of the run holds of its one crystal: the summary table by
    name (overall, low and high), the limit used, and the cell."""
    crystal = next(iter((xia2_json.get("_crystals") or {}).values()), {})
    scaler = crystal.get("_scaler") or {}
    table = next(iter((scaler.get("_scalr_statistics") or {}).values()), {})
    limits = scaler.get("_scalr_resolution_limits") or {}
    limit = next(iter(limits.values()), None)
    reached = [i.get("_intgr_reso_high") for i in (scaler.get("_scalr_integraters") or {}).values()]
    return {
        "table": table,
        "limit": limit[0] if limit else None,
        "integrated_to": min((d for d in reached if d), default=None),
        "cell": scaler.get("_scalr_cell"),
        "cell_su": scaler.get("_scalr_cell_esd"),
        "likely": scaler.get("_scalr_likely_spacegroups") or [],
    }
