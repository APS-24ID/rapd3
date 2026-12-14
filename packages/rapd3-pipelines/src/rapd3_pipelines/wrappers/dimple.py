"""The DIMPLE wrapper: its command line, its log, its version and how it fails.

DIMPLE places a model in a merged MTZ (rigid-body refinement, or molecular
replacement when R stays above a threshold), refines it with REFMAC and looks
for unmodelled density. It writes `dimple.log` in its output folder, a file
Python's configparser reads, one section per program it ran: that is what this
reads, never the printed screen.

CCP4 programs need CCP4's environment, not only its folder on the PATH. When
`$CCP4` is not set, the wrapper takes the environment from `ccp4.setup-sh` beside
the `dimple` it finds, so a worker started by a service still runs it.
"""

import configparser
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar

from rapd3.runner.programs import Runner

_VERSION = re.compile(r"(?:^|\s)dimple\s+(\d+(?:\.\d+)+)", re.MULTILINE)
_ERROR = re.compile(r"^Error: (.+?)\.?\s*$", re.MULTILINE)

# DIMPLE's own errors that are the crystal's answer, not trouble with the software.
NEGATIVE = (
    (re.compile(r"no (phaser|molrep) solution", re.IGNORECASE), "model_did_not_fit"),
    (re.compile(r"too big to fit in the unit cell", re.IGNORECASE), "cell_mismatch"),
)


class DimpleError(Exception):
    """DIMPLE stopped: its reason, the contract's negative reason if it is one, its status."""

    def __init__(self, reason: str, negative: str | None, returncode: int | None):
        super().__init__(f"dimple: {reason}")
        self.reason = reason
        self.negative = negative
        self.returncode = returncode


def parse_version(text: str) -> str | None:
    m = _VERSION.search(text)
    return m.group(1) if m else None


@lru_cache(maxsize=8)
def _ccp4_environment(found: str | None, ccp4: str | None) -> tuple[tuple[str, str], ...]:
    if ccp4 or not found:
        return ()
    setup = Path(os.path.realpath(found)).parent / "ccp4.setup-sh"
    if not setup.is_file():
        return ()
    try:
        done = subprocess.run(
            ["/bin/sh", "-c", '. "$0" >/dev/null 2>&1; env -0', str(setup)],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    pairs = (item.partition(b"=") for item in done.stdout.split(b"\0") if b"=" in item)
    env = {k.decode(errors="replace"): v.decode(errors="replace") for k, _, v in pairs}
    return tuple(sorted((k, v) for k, v in env.items() if os.environ.get(k) != v))


def ccp4_environment(executable: str = "dimple") -> dict[str, str]:
    """What CCP4's setup script adds to this environment; empty when `$CCP4` is set."""
    return dict(_ccp4_environment(shutil.which(executable), os.environ.get("CCP4")))


@dataclass
class DimpleRun:
    """A finished DIMPLE run: its folder and its log, section by section."""

    folder: Path
    log: dict[str, dict[str, Any]]

    @property
    def model(self) -> Path:
        return self.folder / "final.mmcif"

    @property
    def map_coefficients(self) -> Path:
        return self.folder / "final.mtz"

    def sections(self, prefix: str) -> list[dict[str, Any]]:
        return [v for k, v in self.log.items() if k.startswith(prefix)]


class Dimple:
    program: ClassVar[str] = "dimple"
    minimum: ClassVar[str | None] = None

    def __init__(self, runner: Runner, *, executable: str = "dimple"):
        self.runner = runner
        self.executable = executable
        self.env = ccp4_environment(executable)
        runner.env = {**(runner.env or {}), **self.env}
        self.version = runner.version(self.program, lambda _p: self.probe(executable))

    @staticmethod
    def probe(executable: str = "dimple") -> str | None:
        env = {**os.environ, **ccp4_environment(executable)}
        try:
            done = subprocess.run(
                [executable, "--version"],
                capture_output=True,
                text=True,
                timeout=60,
                env=env,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return parse_version(done.stdout + "\n" + done.stderr)

    def run(
        self,
        mtz: Path,
        model: Path,
        *,
        output: str = "dimple",
        free_flags: str = "-",
        mr_when_r: float = 0.4,
        jelly: int = 4,
        restr_cycles: int = 8,
        blobs: bool = True,
    ) -> DimpleRun:
        """Run DIMPLE; `free_flags` "-" keeps the data's own FreeR_flag (value 0 is free)."""
        command = [
            self.executable,
            "-R",
            free_flags,
            "--mr-when-r",
            f"{mr_when_r:g}",
            "--jelly",
            str(jelly),
            "--restr-cycles",
            str(restr_cycles),
            *([] if blobs else ["--no-blob-search"]),
            str(mtz),
            str(model),
            output,
        ]
        call = self.runner.run(command, log_name="dimple.out", version=self.version)
        folder = self.runner.workdir / output
        log = read_log(folder / "dimple.log")
        if not call.ok:
            text = Path(call.log).read_text(errors="replace")
            errors = _ERROR.findall(text)
            reason = errors[-1].strip() if errors else _last_line(text) or "no reason given"
            negative = None
            if call.returncode is not None and call.returncode > 0:
                negative = next((n for rx, n in NEGATIVE if rx.search(reason)), None)
            raise DimpleError(reason, negative, call.returncode)
        missing = [p.name for p in (folder / "final.mmcif", folder / "final.mtz") if not p.exists()]
        if missing:
            raise DimpleError(f"finished but wrote no {', '.join(missing)}", None, call.returncode)
        return DimpleRun(folder, log)


def read_log(path: Path) -> dict[str, dict[str, Any]]:
    """`dimple.log` as {section: {key: value}}, values read as JSON where they are JSON.

    Sections of the same name (a program run twice) get " #2", " #3" added.
    """
    if not path.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    name, body = None, []

    def close():
        if name is None:
            return
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        try:
            parser.read_string("[s]\n" + "\n".join(body))
        except configparser.Error:
            return
        key, n = name, 2
        while key in out:
            key, n = f"{name} #{n}", n + 1
        out[key] = {k: _value(v) for k, v in parser["s"].items()}

    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("#"):
            continue
        m = re.match(r"^\[(.+)\]\s*$", line)
        if m:
            close()
            name, body = m.group(1), []
        elif name is not None:
            body.append(line)
    close()
    return out


def _value(text: str) -> Any:
    text = text.strip()
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        pass
    if text.startswith("(") and text.endswith(")"):
        try:
            return json.loads("[" + text[1:-1] + "]")
        except (json.JSONDecodeError, ValueError):
            pass
    return text


def _last_line(text: str) -> str | None:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:300] if lines else None
