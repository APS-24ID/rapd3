"""The sherd wrapper: its command line, its report, its version and how it fails.

`sherd place` places a model in a merged MTZ, refines it with Servalcat and lists the
density the model does not explain. It writes `report.json` from the start and after
every step, whatever happens: that is what this reads, never the printed screen.

It exits with 0 when it is satisfied, with 2 when it finished but does not trust the
model (`suspect`, `bad_rfree`), and with 1 when it stopped.

It is installed in an environment of its own, and uses CCP4's programs from the PATH.
When `$CCP4` is not set, the wrapper takes CCP4's environment from `ccp4.setup-sh`
beside the `dimple` it finds.
"""

import json
import re
import shutil
from dataclasses import dataclass
from email.parser import Parser
from pathlib import Path
from typing import Any, ClassVar

from rapd3.runner.programs import Runner
from rapd3_pipelines.wrappers.ccp4 import ccp4_environment

FINISHED = {"ok", "suspect", "bad_rfree"}
_NO_SOLUTION = re.compile(r"no solution", re.IGNORECASE)
_TOO_BIG = re.compile(r"does not fit the data's asymmetric unit", re.IGNORECASE)


class SherdError(Exception):
    """sherd stopped: its reason, the contract's negative reason if it is one, its status."""

    def __init__(self, reason: str, negative: str | None, returncode: int | None):
        super().__init__(f"sherd: {reason}")
        self.reason = reason
        self.negative = negative
        self.returncode = returncode


@dataclass
class SherdRun:
    """A finished run: its folder and its report."""

    folder: Path
    report: dict[str, Any]

    @property
    def model(self) -> Path:
        return self.folder / "final.mmcif"

    @property
    def map_coefficients(self) -> Path:
        return self.folder / "final.mtz"

    @property
    def page(self) -> Path:
        return self.folder / "report.html"


def installed_version(executable: str = "sherd") -> str | None:
    """The version of the sherd found, from what its installer left beside it.

    sherd has no `--version`. Its version number seldom changes, so the commit is added
    when it was installed from git: `0.0.1+fdf77a2`.
    """
    found = shutil.which(executable)
    if found is None:
        return None
    environment = Path(found).resolve().parent.parent
    for info in sorted(environment.glob("lib/python*/site-packages/sherd-*.dist-info")):
        try:
            version = Parser().parsestr((info / "METADATA").read_text())["Version"]
        except OSError:
            continue
        try:
            source = json.loads((info / "direct_url.json").read_text())
            commit = source.get("vcs_info", {}).get("commit_id")
        except (OSError, ValueError):
            commit = None
        if version:
            return f"{version}+{commit[:7]}" if commit else version
    return None


class Sherd:
    program: ClassVar[str] = "sherd"
    minimum: ClassVar[str | None] = None

    def __init__(self, runner: Runner, *, executable: str = "sherd"):
        self.runner = runner
        self.executable = executable
        self.env = ccp4_environment()
        self.version = runner.version(self.program, lambda _p: self.probe(executable))

    @staticmethod
    def probe(executable: str = "sherd") -> str | None:
        return installed_version(executable)

    @staticmethod
    def problem(executable: str = "sherd") -> str | None:
        """Why this sherd cannot be used here, or None."""
        path = ccp4_environment().get("PATH")
        if shutil.which("phaser", path=path) is None:
            return "sherd needs CCP4: no phaser on the PATH, and no ccp4.setup-sh beside a dimple"
        return None

    def run(
        self,
        mtz: Path,
        model: Path,
        *,
        output: str = "sherd",
        mr_when_r: float | None = None,
        blob_z: float = 3.5,
        minutes: float = 30,
    ) -> SherdRun:
        command = [
            self.executable,
            "place",
            str(mtz),
            str(model),
            output,
            "--no-pictures",
            "--minutes",
            f"{minutes:g}",
            "--z",
            f"{blob_z:g}",
            *(["--mr-when-r", f"{mr_when_r:g}"] if mr_when_r is not None else []),
        ]
        call = self.runner.run(
            command,
            log_name="sherd.out",
            version=self.version,
            env=self.env,
            timeout_s=60 * minutes + 120,  # it stops itself first, and says where it was
        )
        folder = self.runner.workdir / output
        report = read_report(folder / "report.json")
        if report.get("status") not in FINISHED or call.returncode not in (0, 2):
            text = Path(call.log).read_text(errors="replace")
            reason, negative = _why(report, text)
            if call.returncode != 1:  # it ends with 1 when it stops by itself
                negative = None
            raise SherdError(reason, negative, call.returncode)
        run = SherdRun(folder, report)
        missing = [p.name for p in (run.model, run.map_coefficients) if not p.exists()]
        if missing:
            raise SherdError(f"finished but wrote no {', '.join(missing)}", None, call.returncode)
        return run


def read_report(path: Path) -> dict[str, Any]:
    try:
        report = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return report if isinstance(report, dict) else {}


def _why(report: dict, printed: str) -> tuple[str, str | None]:
    """The reason sherd stopped, and the contract's negative reason if the crystal gave it.

    No solution counts only when Phaser itself said so in every search it was given: one
    that crashed or ran out of time has not answered.
    """
    lines = [ln.strip() for ln in printed.splitlines() if ln.strip()]
    errors = [ln.removeprefix("error").strip() for ln in lines if ln.startswith("error ")]
    notes = report.get("notes") or []
    reason = (errors or notes[-1:] or lines[-1:] or ["no reason given"])[-1][:300]
    if _TOO_BIG.search(reason):
        return reason, "cell_mismatch"
    tried = (report.get("mr") or {}).get("tried") or []
    said = [str(t.get("error") or "") for t in tried]
    if said and all("Sorry" in e and _NO_SOLUTION.search(e) for e in said):
        return "Phaser found no solution", "model_did_not_fit"
    return reason, None
