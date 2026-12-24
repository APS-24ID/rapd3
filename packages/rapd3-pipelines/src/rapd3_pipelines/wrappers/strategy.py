"""The rapd3-strategy wrapper: a snapshot's integrated reflections to a collection plan.

rapd3-strategy (https://github.com/APS-24ID/rapd3-strategy) is a program of its own,
which reads DIALS's files. It writes its plan as JSON, which is what this reads.
"""

import json
import re
from pathlib import Path
from typing import ClassVar

from rapd3.runner.programs import Runner, probe_version

SCHEMA = "rapd3-strategy/plan/1"


class StrategyError(Exception):
    """It made no plan, with the reason it gave."""


def parse_version(text: str) -> str | None:
    m = re.match(r"(\d+(?:\.\w+)+)$", text.strip())
    return m.group(1) if m else None


class Strategy:
    program: ClassVar[str] = "rapd3-strategy"
    minimum: ClassVar[str | None] = None

    def __init__(self, runner: Runner, *, folder: Path):
        self.runner = runner
        self.folder = folder
        self.version = runner.version(self.program, self.probe)
        self.log: Path | None = None

    @staticmethod
    def probe(executable: str = "rapd3-strategy") -> str | None:
        return probe_version([executable, "--version"], parse_version)

    def plan(self, expt: str, refl: str, *, exposure: float, transmission: float, options=()):
        """The plan as rapd3-strategy writes it. `transmission` is a fraction, as its are."""
        name = "strategy_plan.json"
        call = self.runner.run(
            [
                self.program,
                *("plan", expt, refl, "--json", name),
                *("--snapshot-exposure", f"{exposure:g}"),
                *("--snapshot-transmission", f"{transmission:g}"),
                *options,
            ],
            log_name="rapd3-strategy.out",
            version=self.version,
            cwd=self.folder,
        )
        self.log = Path(call.log)
        if not call.ok:
            said = [x for x in self.log.read_text(errors="replace").splitlines() if x.strip()]
            raise StrategyError(said[-1].strip() if said else f"status {call.returncode}")
        found = json.loads((self.folder / name).read_text())
        if found.get("schema") != SCHEMA:
            raise StrategyError(f"its plan is {found.get('schema')}, not {SCHEMA}")
        return found
