"""The one way a wrapper starts a program (rapd3-rebuild.md section 5.2).

Every call is recorded: the exact command line, the times, the exit status and
the program's version as it reports it, so provenance is complete without the
tool's author doing anything. Every call has a time limit, and a time-out is a
stated failure. What is recorded never holds a secret: secret values are replaced
in the command, and in the program's log once it has finished.
"""

import logging
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger(__name__)

REDACTED = "[secret]"
DEFAULT_TIMEOUT_S = 3600.0

# rapd3 and the programs it starts only read the beamline's HDF5 files. On network
# storage, such as NFS, a file often cannot be locked, and HDF5 then refuses to open
# it; so they open it unlocked, unless the environment says otherwise. HDF5 reads
# this once, as it loads, so a program is given it as it starts.
HDF5_UNLOCKED = {"HDF5_USE_FILE_LOCKING": "FALSE"}


def program_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The environment a program rapd3 starts is given."""
    return {**HDF5_UNLOCKED, **os.environ, **(extra or {})}


class ProgramError(Exception):
    """A program could not be run, or did not finish."""


class ProgramNotFound(ProgramError):
    pass


class ProgramTimedOut(ProgramError):
    pass


@dataclass
class Call:
    """One program run, as provenance records it."""

    name: str
    version: str | None
    command: list[str]
    started: str
    ended: str
    seconds: float
    returncode: int | None
    log: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


@dataclass
class Runner:
    """Starts programs for one job and keeps the record of each call."""

    workdir: Path
    secrets: list[str] = field(default_factory=list)
    timeout_s: float = DEFAULT_TIMEOUT_S
    env: dict[str, str] | None = None
    calls: list[Call] = field(default_factory=list)
    _versions: dict[str, str | None] = field(default_factory=dict)
    on_call: Callable[[Call], None] | None = None

    def version(self, program: str, probe: Callable[[str], str | None]) -> str | None:
        """The program's version, asked once per job through the wrapper's probe."""
        if program not in self._versions:
            self._versions[program] = probe(program)
        return self._versions[program]

    def redact(self, text: str) -> str:
        for secret in self.secrets:
            if secret:
                text = text.replace(secret, REDACTED)
        return text

    def run(
        self,
        command: list[str],
        *,
        log_name: str,
        version: str | None = None,
        cwd: Path | None = None,
        timeout_s: float | None = None,
        stdin: str | None = None,
        env: dict[str, str] | None = None,
        watch: Callable[[], None] | None = None,
        watch_s: float = 5.0,
    ) -> Call:
        """Run a program to the end, its output to a log in the work directory.

        `stdin` is given to the program as its input, and kept beside the log as
        `<log name>.in`; `env` is added to its environment. `watch` is called every
        `watch_s` seconds while it runs, for a wrapper that follows a long program's own
        log; a watch that raises stops nothing.

        Raises ProgramNotFound or ProgramTimedOut; a non-zero exit is returned in
        the call for the wrapper to turn into its own named error.
        """
        cwd = cwd or self.workdir
        log = self.workdir / log_name
        limit = timeout_s or self.timeout_s
        started = datetime.now(UTC)
        t0 = time.perf_counter()
        returncode: int | None = None
        timed_out = False
        given = self.workdir / f"{log_name}.in" if stdin is not None else Path(os.devnull)
        if stdin is not None:
            given.write_text(self.redact(stdin))
        try:
            with log.open("w") as out, given.open() as keywords:
                proc = subprocess.Popen(
                    command,
                    cwd=cwd,
                    stdin=keywords,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    env=program_env({**(self.env or {}), **(env or {})}),
                )
                try:
                    returncode = _wait(proc, limit, watch, watch_s)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                    timed_out = True
        except FileNotFoundError:
            raise ProgramNotFound(f"{command[0]} not found on PATH") from None
        finally:
            self._scrub(log)
        call = Call(
            name=Path(command[0]).name,
            version=version,
            command=[self.redact(c) for c in command],
            started=started.isoformat(timespec="milliseconds"),
            ended=datetime.now(UTC).isoformat(timespec="milliseconds"),
            seconds=round(time.perf_counter() - t0, 3),
            returncode=returncode,
            log=str(log),
            timed_out=timed_out,
        )
        self.calls.append(call)
        if self.on_call:
            self.on_call(call)
        if timed_out:
            raise ProgramTimedOut(f"{' '.join(call.command[:2])} ran past {limit:.0f} s")
        return call

    def _scrub(self, log: Path) -> None:
        if not self.secrets or not log.exists():
            return
        text = log.read_text(errors="replace")
        clean = self.redact(text)
        if clean != text:
            log.write_text(clean)


def _wait(
    proc: subprocess.Popen, limit: float, watch: Callable[[], None] | None, every: float
) -> int:
    if watch is None:
        return proc.wait(timeout=limit)
    end = time.monotonic() + limit
    while True:
        left = end - time.monotonic()
        try:
            return proc.wait(timeout=max(0.0, min(every, left)))
        except subprocess.TimeoutExpired:
            if left <= every:
                raise
        try:
            watch()
        except Exception:
            log.exception("following %s failed", proc.args)


def probe_version(command: list[str], parse: Callable[[str], str | None]) -> str | None:
    """Ask a program its version; None if it cannot say."""
    try:
        done = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse((done.stdout + done.stderr).strip())
