"""The planner: rules that propose jobs when something happens (ADR 0004).

A rule is a class found by the `rapd3.rules` entry point, as a pipeline is. It
declares:

- `name` and `version`, recorded as the requester of every job it proposes
  (`{"kind": "rule", "id": "<name>@<version>"}`), so a result says why it ran;
- `listens`, the kinds of hub event it is told about, such as `job.queued`;
- `Options`, a pydantic model of the settings a site gives it;
- `propose(event, view, options)`, which returns the jobs it wants, as
  `JobRequest`s, or none; or a `FindStructures`, for the hub to look in the PDB;
- `last`, optional: true for a rule told of each event after the others, so that it sees
  what they proposed.

A rule only proposes: the hub creates and checks each job as it would a person's.
It sees the records through a read-only `View` and keeps no state of its own, so
the same event and records give the same answer. A rule that raises is recorded as
a `rule.failed` event and skipped; nothing else is affected.
"""

import logging
import tomllib
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path

from pydantic import ValidationError

log = logging.getLogger(__name__)

ENTRY_POINTS = "rapd3.rules"
# The rule that looks for known structures, and the pipeline it proposes (ADR 0030)
FINDS, FIND_PIPELINE = "find-known-structure", "find-structure"


@dataclass(frozen=True)
class JobRequest:
    """A job a rule wants: the hub fills in the rest, as for `queue_job`."""

    pipeline: str
    settings: dict = field(default_factory=dict)
    priority: int = 0
    inputs: list[dict] = field(default_factory=list)
    waits_for: str | None = None
    dataset_id: str | None = None
    standard: bool = False  # the job whose result is the answer (signalling note, 13)
    time_limit_s: float | None = None  # None: the pipeline's own


@dataclass(frozen=True)
class FindStructures:
    """What a rule wants looked up: the PDB entries whose cell and symmetry are a
    reduction's. A rule calls no other system, so the hub looks (`hub/structures.py`),
    and tells of them in the event `structures.found`."""

    dataset_id: str
    reduction: str  # the job
    cell: list[float]
    space_group: str
    within: float = 0.05
    within_degrees: float = 2.0
    each: int = 4  # entries of the same molecules
    most: int = 40


class View:
    """What a rule may read: datasets, jobs, and a project's files. Plain dicts, read-only."""

    def __init__(self, hub, rules: Collection[str] = ()):
        self._hub = hub
        self.rules = frozenset(rules)  # the names of those that run

    def dataset(self, dataset_id: str) -> dict | None:
        """The dataset as the API gives it, with the meta its sender gave."""
        from rapd3.hub.api import dataset_dict
        from rapd3.hub.hub import NotFound

        try:
            found = self._hub.dataset(dataset_id)
        except NotFound:
            return None
        return dataset_dict(found) | {"meta": dict(found.meta or {})}

    def job(self, job_id: str) -> dict | None:
        from rapd3.hub.api import job_dict
        from rapd3.hub.hub import NotFound

        try:
            return job_dict(self._hub.job(job_id))
        except NotFound:
            return None

    def jobs_for(self, dataset_id: str) -> list[dict]:
        from rapd3.hub.api import job_dict

        return [job_dict(j) for j in self._hub.jobs(dataset_id=dataset_id, limit=1000)]

    def summary(self, job_id: str) -> dict:
        """The summary of a job's result, empty if it has none."""
        from rapd3.hub.hub import NotFound

        try:
            result_id = self._hub.job(job_id).result_id
            return (self._hub.result(result_id).get("summary") or {}) if result_id else {}
        except NotFound:
            return {}

    def can_find(self) -> bool:
        """Whether this hub looks for structures in the PDB."""
        return self._hub.structures is not None

    def own_models(
        self, dataset_id: str, summary: dict, *, within: float, within_degrees: float
    ) -> list[dict]:
        """The models refined earlier for the dataset's own group on crystals like the one
        of this `reduce/1` summary, best first; none unless they would be tried."""
        from rapd3.hub.structures import cell_of, own_models

        crystal = cell_of(summary)
        if crystal is None or FINDS not in self.rules or FIND_PIPELINE not in self.taken():
            return []
        return self._hub._read(
            lambda tx: own_models(tx, dataset_id, crystal, within=within, degrees=within_degrees)
        )

    def taken(self) -> set[str]:
        """The pipelines some worker of the pool takes, by what each last said, whether
        or not it is there now."""
        return {p for w in self._hub.workers() for p in (w.ready or {}).get("takes", [])}

    def project_of(self, dataset_id: str | None) -> str | None:
        """The dataset's project. Until datasets and projects are records (M2), the
        hub's one project, if it has one."""
        return self._hub.project_id

    def project_files(self, project_id: str) -> list[dict]:
        """Oldest first."""
        from rapd3.hub.api import project_file_dict

        files = [project_file_dict(f) for f in self._hub.project_files(project_id)]
        return sorted(files, key=lambda f: (f["added"], f["name"]))


def requester(rule) -> dict:
    return {"kind": "rule", "id": f"{rule.name}@{rule.version}"}


def find_rules() -> dict[str, type]:
    return {ep.name: ep.load() for ep in entry_points(group=ENTRY_POINTS)}


class RuleOptionsError(ValueError):
    """The site's file of rule options cannot be used, and why."""


def read_options(path: Path, find: Callable[[], dict[str, type]] = find_rules) -> dict[str, dict]:
    """A site's options for the rules, from a TOML file with a table for each by name,
    such as `[characterise-when-complete.settings]`."""
    try:
        options = tomllib.loads(path.read_text())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise RuleOptionsError(f"{path}: {error}") from None
    rules = find()
    for name, given in options.items():
        if name not in rules:
            raise RuleOptionsError(
                f"{path}: no rule {name!r}; there are {', '.join(sorted(rules))}"
            )
        try:
            rules[name].Options.model_validate(given)
        except ValidationError as error:
            first = error.errors()[0]
            where = ".".join(map(str, (name, *first["loc"])))
            raise RuleOptionsError(f"{path}: {where}: {first['msg']}") from None
    return options


class Planner:
    """Tells each rule of the events it listens for, and queues what it proposes."""

    def __init__(self, hub, rules: dict[str, type], options: dict[str, dict] | None = None):
        self.hub, self.view = hub, View(hub, rules)
        options = options or {}
        ordered = sorted(rules.items(), key=lambda r: getattr(r[1], "last", False))
        self.rules = [(rule(), rule.Options(**options.get(name, {}))) for name, rule in ordered]
        hub.listeners.append(self.on_event)

    def on_event(self, event: dict) -> None:
        for rule, options in self.rules:
            if event["kind"] not in rule.listens:
                continue
            try:
                for request in rule.propose(event, self.view, options) or []:
                    self._queue(rule, request)
            except Exception as error:
                log.exception("rule %s failed on event %s", rule.name, event["seq"])
                self.hub.note(
                    "rule.failed",
                    dataset_id=event.get("dataset_id"),
                    rule=rule.name,
                    version=rule.version,
                    on_event=event["seq"],
                    error=f"{type(error).__name__}: {error}",
                )

    def _queue(self, rule, request: JobRequest | FindStructures) -> None:
        if isinstance(request, FindStructures):
            if self.hub.structures is not None:
                self.hub.structures.ask(request)
            return
        self.hub.queue_job(
            pipeline=request.pipeline,
            requester=requester(rule),
            dataset_id=request.dataset_id,
            settings=request.settings,
            priority=request.priority,
            waits_for=request.waits_for,
            inputs=request.inputs,
            standard=request.standard,
            time_limit_s=request.time_limit_s,
        )


def start_planner(
    hub,
    *,
    without: list[str] = (),
    options: dict[str, dict] | None = None,
    find: Callable[[], dict[str, type]] = find_rules,
) -> Planner:
    rules = {name: rule for name, rule in find().items() if name not in without}
    return Planner(hub, rules, options)
