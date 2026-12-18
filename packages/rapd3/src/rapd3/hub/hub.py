"""The hub's record of datasets, jobs and results, and every change to them.

Each method is one transaction: the change, and the event that announces it,
are written together or not at all, so the event log never says something the
record does not hold (section 10 of the signalling note). Listeners (the
`events` stream, Server-Sent Events) are told after the commit.

Every report from a worker names the job and its attempt, and is taken only from
the worker holding that attempt; anything else is a `StaleReport`. A report
repeated after it was recorded is the same report, and changes nothing (section 7).
"""

import hashlib
import logging
import secrets
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rapd3.contract import ledger as ledger_rules
from rapd3.contract.result import check_result, first_error
from rapd3.contract.summaries import validate_summary
from rapd3.hub import signals
from rapd3.hub.models import (
    Anticipation,
    Dataset,
    Event,
    Job,
    LedgerEntry,
    Location,
    ProjectFile,
    Result,
    Worker,
)
from rapd3.hub.store import WRITE
from rapd3.ids import new_id
from rapd3.runner.pipeline import find_pipeline, needs, required

log = logging.getLogger(__name__)

JOB_STATES = ("queued", "running", "succeeded", "negative", "failed", "lost", "cancelled")
FINAL = frozenset(JOB_STATES[2:])
ANSWERS = frozenset({"succeeded", "negative"})
DEFAULT_TIME_LIMIT_S = 3600.0


class HubError(Exception):
    pass


class NotFound(HubError):
    pass


class JobStateError(HubError):
    """The change does not apply to a job in its present condition."""


class StaleReport(HubError):
    """A report about an attempt the sender does not hold: dropped, with a warning."""


class BadSettings(HubError, ValueError):
    pass


class Conflict(HubError):
    """The change would contradict what the hub already holds."""


PROJECT_FILE_KINDS = frozenset({"model", "sequence", "free_set", "other"})


_INPUT_KEYS = frozenset({"as", "kind", "job_id", "role", "project_id", "name"})


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _another(record, source, source_id) -> bool:
    """Whether a dataset or anticipation found by path or sender reference belongs to
    another collection: both are known by their source's id, and the ids differ."""
    return bool(
        source
        and source_id
        and record.source_dataset_id
        and (record.source, record.source_dataset_id) != (source, source_id)
    )


class Hub:
    def __init__(
        self,
        sessions: sessionmaker,
        *,
        clock: Callable[[], str] = _now,
        pipelines: Callable[[str], type] = find_pipeline,
        project_id: str | None = None,
    ):
        self.sessions = sessions
        self.find_pipeline = pipelines
        # Every dataset's project, until datasets and projects are records (M2)
        self.project_id = project_id
        self.clock = clock
        self.listeners: list[Callable[[dict], None]] = []

    # Transactions and events

    @contextmanager
    def _write(self) -> Iterator[tuple[Session, list[Event]]]:
        added: list[Event] = []
        with self.sessions.begin() as session:
            session.connection(execution_options={WRITE: True})  # takes the write lock now
            yield session, added
        for event in added:
            out = event_dict(event)
            for listener in self.listeners:
                try:
                    listener(out)
                except Exception:  # a listener's fault never undoes the record
                    log.exception("event listener failed on event %s", event.seq)

    def _event(
        self,
        session: Session,
        added: list,
        kind: str,
        /,
        *,
        job: Job | None = None,
        dataset_id: str | None = None,
        **body,
    ) -> Event:
        if job is not None:
            dataset_id = job.dataset_id
            body = {
                "attempt": job.attempt,
                "question": job.question,
                "pipeline": job.pipeline,
                "standard": job.standard,
            } | body
        event = Event(
            at=self.clock(),
            kind=kind,
            dataset_id=dataset_id,
            job_id=job.id if job else None,
            body=body,
        )
        session.add(event)
        session.flush()  # gives it its seq
        added.append(event)
        return event

    # Datasets

    def add_dataset(
        self,
        *,
        storage: str,
        key: str,
        source: str | None = None,
        source_dataset_id: str | None = None,
        kind: str = "run",
        first: int | None = None,
        last: int | None = None,
        meta: dict | None = None,
    ) -> tuple[Dataset, bool]:
        """The dataset a signal is about: found again if known, otherwise recorded.

        A repeated signal is matched on the sender's source and its own dataset id,
        otherwise on the original location (section 4). Returns the dataset and
        whether it is new.
        """
        with self._write() as (s, added):
            found = None
            if source and source_dataset_id:
                found = s.scalar(
                    select(Dataset).where(
                        Dataset.source == source, Dataset.source_dataset_id == source_dataset_id
                    )
                )
            if found is None:
                found = s.scalar(
                    select(Dataset)
                    .join(Location)
                    .where(Location.storage == storage, Location.key == key, Location.original)
                )
            if found is not None:
                if not any(loc.storage == storage and loc.key == key for loc in found.locations):
                    found.locations.append(
                        Location(storage=storage, key=key, original=False, added=self.clock())
                    )
                return found, False
            now = self.clock()
            dataset = Dataset(
                id=new_id(),
                created=now,
                source=source,
                source_dataset_id=source_dataset_id,
                kind=kind,
                state="complete",
                first=first,
                last=last,
                meta=meta or {},
            )
            dataset.locations.append(Location(storage=storage, key=key, original=True, added=now))
            s.add(dataset)
            s.flush()
            self._event(
                s,
                added,
                "dataset.complete",
                dataset_id=dataset.id,
                dataset_kind=kind,
                storage=storage,
                key=key,
                first=first,
                last=last,
                source=source,
                source_dataset_id=source_dataset_id,
            )
            return dataset, True

    def datasets(self, limit: int = 100) -> list[Dataset]:
        """The newest datasets, oldest of them first."""
        with self.sessions() as s:
            found = list(s.scalars(select(Dataset).order_by(Dataset.created.desc()).limit(limit)))
            for dataset in found:
                dataset.locations  # noqa: B018 - loaded while the session is open
            return found[::-1]

    def dataset(self, dataset_id: str) -> Dataset:
        with self.sessions() as s:
            found = s.get(Dataset, dataset_id)
            if found is None:
                raise NotFound(f"no dataset {dataset_id}")
            found.locations  # noqa: B018 - loaded while the session is open
            return found

    # Signals from senders (signalling note, sections 3.1 to 3.3 and 4)

    def receive_signal(self, body: dict, *, sender: str, msg_id: str | None = None) -> str:
        """Act on one `signal.dataset`. Safe to repeat: a state the dataset is already
        past is dropped, so a signal delivered again changes nothing. Returns what was
        done, for the log."""
        problem = signals.problem(body)
        if problem:
            self.note(
                "signal.refused",
                reason=problem,
                sender=sender,
                msg_id=msg_id,
                sender_ref=body.get("sender_ref"),
                state=body.get("state"),
            )
            return f"refused: {problem}"
        state = body["state"]
        source, source_id = signals.source_of(body)
        with self._write() as (s, added):
            if state in ("anticipated", "withdrawn"):
                return self._anticipation(s, added, body, source, source_id)
            storage, key = body["storage"], body["files"][0]
            dataset = self._signalled(s, source, source_id, storage, key)
            if dataset is not None and _another(dataset, source, source_id):
                # One dataset holds a path; another collection's data is not its.
                reason = (
                    f"{storage}:{key} holds dataset {dataset.id} of {dataset.source} "
                    f"{dataset.source_dataset_id}, another collection"
                )
                self._event(
                    s,
                    added,
                    "signal.refused",
                    reason=reason,
                    sender=sender,
                    msg_id=msg_id,
                    sender_ref=body.get("sender_ref"),
                    state=state,
                )
                return f"refused: {reason}"
            meta = {k: body[k] for k in signals.KEPT if k in body}
            if len(body["files"]) > 1:
                meta["files"] = body["files"]
            if dataset is None:
                early = self._anticipated(
                    s, source, source_id, body.get("sender_ref"), storage, key
                )
                if early is not None:
                    meta["anticipated_at"] = early.received
                    s.delete(early)
                dataset = Dataset(
                    id=new_id(),
                    created=self.clock(),
                    source=source,
                    source_dataset_id=source_id,
                    kind=body["kind"],
                    state=signals.DATASET_STATE[state],
                    meta=meta,
                )
                dataset.locations.append(
                    Location(storage=storage, key=key, original=True, added=self.clock())
                )
                s.add(dataset)
                s.flush()
                self._dataset_event(s, added, dataset, state)
                return f"new dataset {dataset.id}, {dataset.state}"
            return self._advance(s, added, dataset, state, meta)

    def _signalled(self, s, source, source_id, storage, key) -> Dataset | None:
        if source and source_id:
            found = s.scalar(
                select(Dataset).where(
                    Dataset.source == source, Dataset.source_dataset_id == source_id
                )
            )
            if found is not None:
                return found
        return s.scalar(
            select(Dataset)
            .join(Location)
            .where(Location.storage == storage, Location.key == key, Location.original)
        )

    def _advance(self, s, added, dataset: Dataset, state: str, meta: dict) -> str:
        """A later signal for a dataset the hub holds: the state moves on, or the
        signal is dropped as behind it (section 3.3)."""
        now, was = dataset.state, dataset.meta or {}
        if now == "complete":
            if state == "aborted":
                log.warning("dataset %s: aborted after complete; a sender fault", dataset.id)
            return f"dropped: dataset {dataset.id} is already complete"
        if now == "aborted" and state != "complete":
            return f"dropped: dataset {dataset.id} is already aborted"
        if state == "started":
            return f"dropped: dataset {dataset.id} is already {now}"
        stale = (meta.get("frames_written") or 0) <= (was.get("frames_written") or 0)
        if state == "progress" and stale:
            return f"dropped: progress for dataset {dataset.id} is stale"
        dataset.meta = was | meta
        dataset.state = signals.DATASET_STATE[state]
        self._dataset_event(s, added, dataset, state, corrected=now == "aborted" or None)
        return f"dataset {dataset.id}: {now} -> {dataset.state}"

    def _dataset_event(self, s, added, dataset: Dataset, state: str, **extra) -> None:
        location = next(loc for loc in dataset.locations if loc.original)
        kind = {"started": "dataset.collecting"}.get(state, f"dataset.{state}")
        meta = dataset.meta or {}
        self._event(
            s,
            added,
            kind,
            dataset_id=dataset.id,
            dataset_kind=dataset.kind,
            storage=location.storage,
            key=location.key,
            source=dataset.source,
            source_dataset_id=dataset.source_dataset_id,
            via="signal",
            **{k: meta[k] for k in ("beamline", "expected_frames", "frames_written") if k in meta},
            **{k: v for k, v in extra.items() if v is not None},
        )

    def _anticipated(self, s, source, source_id, sender_ref, storage, key) -> Anticipation | None:
        """The anticipation a signal fulfils or withdraws: by the source's id, by the
        planned path, or by `sender_ref` (section 3.1)."""
        tests = []
        if source and source_id:
            tests.append(
                (Anticipation.source == source) & (Anticipation.source_dataset_id == source_id)
            )
        if storage and key:
            tests.append((Anticipation.storage == storage) & (Anticipation.key == key))
        if sender_ref:
            tests.append(Anticipation.sender_ref == sender_ref)
        for test in tests:
            found = s.scalar(select(Anticipation).where(test))
            if found is not None and not _another(found, source, source_id):
                return found
        return None

    def _anticipation(self, s, added, body: dict, source, source_id) -> str:
        storage = body.get("storage")
        key = (body.get("files") or [None])[0]
        sender_ref = body.get("sender_ref")
        early = self._anticipated(s, source, source_id, sender_ref, storage, key)
        if body["state"] == "withdrawn":
            if early is None:
                return "dropped: withdrawn, but nothing was anticipated"
            s.delete(early)
            self._event(
                s,
                added,
                "dataset.withdrawn",
                anticipation=early.id,
                sender_ref=early.sender_ref,
                reason=body.get("reason") or "withdrawn by its sender",
            )
            return f"anticipation {early.id} withdrawn"
        if early is not None:
            return f"dropped: anticipation {early.id} already known"
        if source and source_id and self._signalled(s, source, source_id, storage, key):
            return "dropped: anticipated, but collecting has already started"
        received = self.clock()
        expires = (
            datetime.fromisoformat(received) + timedelta(seconds=signals.ANTICIPATED_FOR_S)
        ).isoformat(timespec="milliseconds")
        early = Anticipation(
            id=new_id(),
            received=received,
            expires=expires,
            source=source,
            source_dataset_id=source_id,
            sender_ref=sender_ref,
            storage=storage,
            key=key,
            kind=body.get("kind"),
            body=body,
        )
        s.add(early)
        self._event(
            s,
            added,
            "dataset.anticipated",
            anticipation=early.id,
            sender_ref=sender_ref,
            dataset_kind=early.kind,
            storage=storage,
            key=key,
            expires=expires,
            **{k: body[k] for k in ("beamline", "expected_frames", "sample_id") if k in body},
        )
        return f"anticipation {early.id}"

    def anticipations(self) -> list[Anticipation]:
        with self.sessions() as s:
            return list(s.scalars(select(Anticipation).order_by(Anticipation.received)))

    def expire_anticipations(self) -> int:
        """Withdraw each anticipated dataset whose time has passed with no `started`."""
        now = self.clock()
        with self._write() as (s, added):
            gone = list(s.scalars(select(Anticipation).where(Anticipation.expires < now)))
            for early in gone:
                s.delete(early)
                self._event(
                    s,
                    added,
                    "dataset.withdrawn",
                    anticipation=early.id,
                    sender_ref=early.sender_ref,
                    reason="expired: collecting never started",
                )
        return len(gone)

    # Jobs: queued, then running, then one of the final conditions

    def queue_job(
        self,
        *,
        pipeline: str,
        requester: dict,
        dataset_id: str | None = None,
        settings: dict | None = None,
        priority: int = 0,
        standard: bool = False,
        waits_for: str | None = None,
        time_limit_s: float = DEFAULT_TIME_LIMIT_S,
        inputs: list[dict] | None = None,
    ) -> Job:
        """A job, its settings and inputs checked against the pipeline's before it is queued.

        `inputs` are the files the pipeline needs besides images, each named `as` for
        what it needs: `{"as", "kind": "result", "job_id", "role"}` or `{"as", "kind":
        "project_file", "project_id", "name"}`. A result input from a job not yet
        finished makes this job wait for it; the job's dataset is then that job's.
        """
        declared = self.find_pipeline(pipeline)
        settings = dict(settings or {})
        try:
            declared.Settings.model_validate(settings)
        except ValidationError as error:
            raise BadSettings(f"{pipeline}: {first_error(error)}") from None
        inputs = [dict(i) for i in inputs or []]
        with self._write() as (s, added):
            waits_for, dataset_id = self._check_inputs(
                s, declared, inputs, waits_for=waits_for, dataset_id=dataset_id
            )
            if dataset_id is not None and s.get(Dataset, dataset_id) is None:
                raise NotFound(f"no dataset {dataset_id}")
            if waits_for is not None:
                before = s.get(Job, waits_for)
                if before is None:
                    raise NotFound(f"no job {waits_for}")
                if before.state in FINAL and before.state != "succeeded":
                    raise JobStateError(f"job {waits_for} has ended {before.state}")
            job = Job(
                id=new_id(),
                dataset_id=dataset_id,
                question=declared.question,
                pipeline=declared.name,
                settings=settings,
                requester=requester,
                priority=priority,
                standard=standard,
                state="queued",
                attempt=1,
                waits_for=waits_for,
                time_limit_s=time_limit_s,
                queued_at=self.clock(),
                inputs=inputs or None,
            )
            s.add(job)
            s.flush()
            self._event(s, added, "job.queued", job=job, priority=priority, waits_for=waits_for)
            return job

    def _check_inputs(
        self,
        s: Session,
        declared: type,
        inputs: list[dict],
        *,
        waits_for: str | None,
        dataset_id: str | None,
    ) -> tuple[str | None, str | None]:
        wanted = needs(declared)
        names = [i.get("as") for i in inputs]
        for name in names:
            if name not in wanted:
                raise BadSettings(f"{declared.name} takes no input {name!r}")
        if len(set(names)) != len(names):
            raise BadSettings("an input is given twice")
        if missing := [n for n in required(declared) if n not in names]:
            raise BadSettings(f"{declared.name} needs {', '.join(missing)}")
        for item in inputs:
            name, kind = item["as"], wanted[item["as"]]
            if kind.startswith("result:"):
                role = kind.removeprefix("result:")
                if item.get("kind") != "result" or item.get("role") != role:
                    raise BadSettings(f"input {name!r} is a result's {role}")
                before = s.get(Job, item.get("job_id") or "")
                if before is None:
                    raise NotFound(f"no job {item.get('job_id')}")
                if before.state == "succeeded":
                    document = s.get(Result, before.result_id).document
                    if not any(f["role"] == role for f in document.get("files", [])):
                        raise BadSettings(f"the result of job {before.id} has no {role} file")
                elif before.state in FINAL:
                    raise JobStateError(f"job {before.id} has ended {before.state}")
                elif waits_for not in (None, before.id):
                    raise BadSettings("a job can wait for one job only")
                else:
                    waits_for = before.id
                dataset_id = dataset_id or before.dataset_id
                item.update(kind="result", job_id=before.id, role=role)
            else:
                if item.get("kind") != "project_file":
                    raise BadSettings(f"input {name!r} is a project file")
                if s.get(ProjectFile, (item.get("project_id"), item.get("name"))) is None:
                    raise NotFound(
                        f"no file {item.get('name')!r} in project {item.get('project_id')}"
                    )
            for key in [k for k in item if k not in _INPUT_KEYS]:
                item.pop(key)
        return waits_for, dataset_id

    def resolved_inputs(self, job: Job) -> list[dict]:
        """The job's inputs as its offer carries them: each file with its sha256 and size,
        and a result's record hash and where the result says the file is."""
        out = []
        with self.sessions() as s:
            for item in job.inputs or []:
                if item["kind"] == "result":
                    before = s.get(Job, item["job_id"])
                    result = s.get(Result, before.result_id) if before.result_id else None
                    if result is None:
                        raise JobStateError(f"job {before.id} has no result")
                    f = next(
                        (f for f in result.document["files"] if f["role"] == item["role"]), None
                    )
                    if f is None:
                        raise JobStateError(f"the result of job {before.id} has no {item['role']}")
                    out.append(
                        item
                        | {
                            "name": f["name"],
                            "sha256": f["sha256"],
                            "size": f["size"],
                            "record_hash": result.record_hash,
                            "where": f["where"],
                        }
                    )
                else:
                    pf = s.get(ProjectFile, (item["project_id"], item["name"]))
                    out.append(item | {"sha256": pf.sha256, "size": pf.size})
        return out

    # Project files

    def add_project_file(
        self,
        project_id: str,
        name: str,
        *,
        kind: str,
        sha256: str,
        size: int,
        goes_with: str | None = None,
    ) -> tuple[ProjectFile, bool]:
        """Record a project file; the same file again is no change. Returns it, and
        whether it is new. A different file under a name already used is a Conflict.

        `goes_with` names the project file this one is kept for, which must exist: a
        reference free set names the model refined against it.
        """
        if kind not in PROJECT_FILE_KINDS:
            raise BadSettings(
                f"kind {kind!r} is not one of {', '.join(sorted(PROJECT_FILE_KINDS))}"
            )
        with self._write() as (s, added):
            if goes_with is not None and s.get(ProjectFile, (project_id, goes_with)) is None:
                raise NotFound(f"no file {goes_with!r} in project {project_id}")
            found = s.get(ProjectFile, (project_id, name))
            if found is not None:
                if found.sha256 != sha256:
                    raise Conflict(
                        f"project {project_id} already has a different {name}; give it a new name"
                    )
                if found.goes_with != goes_with:
                    raise Conflict(
                        f"{name} is kept in project {project_id} for "
                        f"{found.goes_with or 'no other file'}"
                    )
                return found, False
            record = ProjectFile(
                project_id=project_id,
                name=name,
                kind=kind,
                sha256=sha256,
                size=size,
                added=self.clock(),
                goes_with=goes_with,
            )
            s.add(record)
            s.flush()
            self._event(
                s,
                added,
                "project.file_added",
                project_id=project_id,
                name=name,
                kind=kind,
                sha256=sha256,
                goes_with=goes_with,
            )
            return record, True

    def note(self, kind: str, /, *, dataset_id: str | None = None, **body) -> None:
        """Record an event that changes no record, such as a planner rule's failure."""
        with self._write() as (s, added):
            self._event(s, added, kind, dataset_id=dataset_id, **body)

    def project_file(self, project_id: str, name: str) -> ProjectFile:
        with self.sessions() as s:
            found = s.get(ProjectFile, (project_id, name))
            if found is None:
                raise NotFound(f"no file {name!r} in project {project_id}")
            return found

    def project_files(self, project_id: str) -> list[ProjectFile]:
        with self.sessions() as s:
            return list(
                s.scalars(
                    select(ProjectFile)
                    .where(ProjectFile.project_id == project_id)
                    .order_by(ProjectFile.added, ProjectFile.name)
                )
            )

    def job(self, job_id: str) -> Job:
        with self.sessions() as s:
            return self._job(s, job_id)

    def jobs(
        self,
        *,
        state: str | None = None,
        limit: int = 100,
        waits_for: str | None = None,
        dataset_id: str | None = None,
    ) -> list[Job]:
        """The newest jobs first; only those in a state, waiting for a job, or of a
        dataset, if asked."""
        with self.sessions() as s:
            query = select(Job).order_by(Job.queued_at.desc(), Job.id.desc()).limit(limit)
            if state:
                query = query.where(Job.state == state)
            if waits_for:
                query = query.where(Job.waits_for == waits_for)
            if dataset_id:
                query = query.where(Job.dataset_id == dataset_id)
            return list(s.scalars(query))

    def ready_jobs(self) -> list[Job]:
        """Queued jobs that can start now, most important first, then oldest first."""
        with self.sessions() as s:
            jobs = s.scalars(
                select(Job)
                .where(Job.state == "queued")
                .order_by(Job.priority.desc(), Job.queued_at, Job.id)
            ).all()
            waited = {j.waits_for for j in jobs if j.waits_for}
            done = set(
                s.scalars(select(Job.id).where(Job.id.in_(waited), Job.state == "succeeded"))
            )
            return [j for j in jobs if j.waits_for is None or j.waits_for in done]

    def start_job(self, job_id: str, worker: str) -> Job:
        """The job is given to a worker (its offer is on the worker's stream)."""
        with self._write() as (s, added):
            job = self._job(s, job_id)
            if job.state != "queued":
                raise JobStateError(f"job {job_id} is {job.state}, not queued")
            if job.waits_for and s.get(Job, job.waits_for).state != "succeeded":
                raise JobStateError(f"job {job_id} waits for {job.waits_for}")
            job.state, job.worker, job.started_at = "running", worker, self.clock()
            job.waiting = None
            self._event(s, added, "job.started", job=job, worker=worker)
            return job

    def record_step(
        self,
        job_id: str,
        attempt: int,
        worker: str,
        step: str,
        status: str,
        partial: dict | None = None,
    ) -> Job:
        """A step started or finished, with the summary so far, checked for types only."""
        with self._write() as (s, added):
            job = self._held(s, job_id, attempt, worker)
            body = {"step": step, "status": status, "summary_partial": None, "problem": None}
            if partial is not None:
                try:
                    validate_summary(f"{job.question}/1", partial, partial=True)
                    job.partial, body["summary_partial"] = partial, partial
                except (ValidationError, ValueError) as error:
                    body["problem"] = first_error(error)
            job.step = step
            self._event(s, added, "job.step", job=job, **body)
            return job

    def finish_job(
        self,
        job_id: str,
        attempt: int,
        worker: str,
        outcome: str,
        *,
        document: dict | None = None,
        files: dict[str, Path] | None = None,
        step: str | None = None,
        reason: str | None = None,
    ) -> Job:
        """The worker's last report: a result to check and record, or why there is none.

        A result is checked as `rapd3 verify` checks it, against the files the hub
        now holds. One that fails the check is not recorded, and the job ends
        `failed` at step `result` with the problems as its reason.
        """
        if outcome not in ANSWERS | {"failed", "cancelled"}:
            raise ValueError(f"unknown outcome {outcome!r}")
        with self._write() as (s, added):
            job = self._job(s, job_id)
            if job.state in FINAL and job.attempt == attempt and job.worker == worker:
                return job  # the same report again; the worker missed `job.recorded`
            job = self._held(s, job_id, attempt, worker)
            body: dict = {"outcome": outcome}
            if outcome in ANSWERS:
                problems = self._check(s, job, outcome, document, files or {})
                if problems:
                    outcome, step, reason = "failed", "result", "; ".join(problems)
                    body = {"outcome": outcome}
                else:
                    result = self._record_result(s, job, outcome, document)
                    body |= {
                        "result_id": result.id,
                        "record_hash": result.record_hash,
                        "summary": document["summary"],
                        "files": [
                            {k: f[k] for k in ("role", "name", "sha256", "size")}
                            for f in document["files"]
                        ],
                    }
            if outcome not in ANSWERS:
                job.step, job.reason = step or job.step, reason
                body |= {"step": job.step, "reason": reason}
            job.state, job.ended_at, job.cancel_requested = outcome, self.clock(), None
            self._event(s, added, "job.finished", job=job, **body)
            if outcome != "succeeded":
                self._cancel_waiting(s, added, job)
            return job

    def mark_lost(self, job_id: str, attempt: int, *, retry: bool, why: str) -> Job:
        """The worker stopped answering: queue the job once more as a new attempt, or end it."""
        with self._write() as (s, added):
            job = self._job(s, job_id)
            if job.state != "running" or job.attempt != attempt:
                raise JobStateError(f"job {job_id} attempt {attempt} is not running")
            worker = job.worker
            if retry:
                job.state, job.attempt = "queued", job.attempt + 1
                job.worker = job.started_at = job.step = job.partial = None
            else:
                job.state, job.ended_at, job.reason = "lost", self.clock(), why
            self._event(
                s,
                added,
                "job.lost",
                job=job,
                lost_attempt=attempt,
                worker=worker,
                requeued=retry,
                reason=why,
            )
            if not retry:
                self._cancel_waiting(s, added, job)
            return job

    def cancel_job(self, job_id: str, reason: str, *, by: str) -> Job:
        """Cancel a job. One already with a worker is only asked to stop.

        For a running job this sets `cancel_requested`; the caller sends `job.cancel`
        to its worker, whose `job.finished` with outcome `cancelled` ends it, or
        `cancel_unanswered` does after the grace period (section 9).
        """
        with self._write() as (s, added):
            job = self._job(s, job_id)
            if job.state in FINAL:
                raise JobStateError(f"job {job_id} has already ended {job.state}")
            if job.state == "running":
                job.cancel_requested = f"{reason} (by {by})"
                return job
            job.state, job.ended_at, job.reason = "cancelled", self.clock(), f"{reason} (by {by})"
            self._event(
                s, added, "job.finished", job=job, outcome="cancelled", reason=job.reason, step=None
            )
            self._cancel_waiting(s, added, job)
            return job

    def cancel_unanswered(self, job_id: str) -> Job:
        """The worker did not answer a cancel in time: the job is cancelled without it."""
        with self._write() as (s, added):
            job = self._job(s, job_id)
            if job.state != "running" or not job.cancel_requested:
                raise JobStateError(f"job {job_id} is not being cancelled")
            job.state, job.ended_at = "cancelled", self.clock()
            job.reason = f"{job.cancel_requested}; the worker did not answer"
            self._event(
                s,
                added,
                "job.finished",
                job=job,
                outcome="cancelled",
                reason=job.reason,
                step=job.step,
            )
            self._cancel_waiting(s, added, job)
            return job

    def held(self, job_id: str, attempt: int, worker: str) -> Job:
        """The job, if `worker` holds this attempt of it; otherwise `StaleReport`."""
        with self.sessions() as s:
            return self._held(s, job_id, attempt, worker)

    def set_waiting(self, job_id: str, waiting: dict) -> bool:
        """Why no worker has taken a queued job; a `job.waiting` event only when it changes."""
        with self._write() as (s, added):
            job = self._job(s, job_id)
            if job.state != "queued" or job.waiting == waiting:
                return False
            job.waiting = waiting
            self._event(s, added, "job.waiting", job=job, **waiting)
            return True

    def record_event(self, kind: str, **body) -> dict:
        """An event about no job or dataset, such as `pool.versions_changed`."""
        with self._write() as (s, added):
            return event_dict(self._event(s, added, kind, **body))

    def running_jobs(self) -> list[Job]:
        with self.sessions() as s:
            return list(s.scalars(select(Job).where(Job.state == "running").order_by(Job.id)))

    # Workers

    def add_worker(self, name: str) -> Worker:
        """A worker the hub will read reports from and offer jobs to."""
        with self._write() as (s, _added):
            worker = s.get(Worker, name)
            if worker is None:
                worker = Worker(name=name, added=self.clock(), state="offline")
                s.add(worker)
            worker.removed = None
            return worker

    def issue_token(self, name: str) -> str:
        """A new HTTP token for the worker, replacing any before; only its hash is kept."""
        token = secrets.token_urlsafe(32)
        with self._write() as (s, _added):
            self._worker(s, name).token_hash = hashlib.sha256(token.encode()).hexdigest()
        return token

    def issue_join(self, name: str, *, ttl_s: float = 86400.0) -> tuple[str, str]:
        """A one-time token by which the worker joins from its own machine, and when
        it expires; adds the worker if it is new. Only the token's hash is kept. It is
        hex, as it is typed after --join, where a leading "-" would be read as an option."""
        token = secrets.token_hex(32)
        expires = (datetime.now(UTC) + timedelta(seconds=ttl_s)).isoformat(timespec="milliseconds")
        with self._write() as (s, _added):
            worker = s.get(Worker, name)
            if worker is None:
                worker = Worker(name=name, added=self.clock(), state="offline")
                s.add(worker)
            worker.removed = None
            worker.join_hash = hashlib.sha256(token.encode()).hexdigest()
            worker.join_expires = expires
        return token, expires

    def redeem_join(self, token: str) -> str:
        """The worker a join token names, once: the token is spent whether or not
        anything after fails. Raises NotFound for a token unknown, spent or expired."""
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = datetime.now(UTC).isoformat(timespec="milliseconds")
        with self._write() as (s, _added):
            worker = s.scalar(select(Worker).where(Worker.join_hash == digest))
            if worker is None or worker.removed is not None:
                raise NotFound("no such join token, or it has been used")
            expired = worker.join_expires is not None and worker.join_expires < now
            worker.join_hash, worker.join_expires = None, None
            if expired:
                raise NotFound("the join token has expired; ask for a new one")
            return worker.name

    def set_bus_secret(self, name: str, secret_hash: str | None) -> None:
        with self._write() as (s, _added):
            self._worker(s, name).bus_secret_hash = secret_hash

    def worker_for_token(self, token: str) -> str | None:
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.sessions() as s:
            worker = s.scalar(
                select(Worker).where(Worker.token_hash == digest, Worker.removed.is_(None))
            )
            return worker.name if worker else None

    def remove_worker(self, name: str) -> Worker:
        with self._write() as (s, _added):
            worker = self._worker(s, name)
            worker.removed, worker.state, worker.token_hash = self.clock(), "offline", None
            worker.bus_secret_hash = None
            worker.join_hash = worker.join_expires = None
            return worker

    def workers(self, *, include_removed: bool = False) -> list[Worker]:
        with self.sessions() as s:
            query = select(Worker).order_by(Worker.name)
            if not include_removed:
                query = query.where(Worker.removed.is_(None))
            return list(s.scalars(query))

    def worker(self, name: str) -> Worker:
        with self.sessions() as s:
            return self._worker(s, name)

    def set_worker(
        self, name: str, state: str, *, ready: dict | None = None, job_id: str | None = None
    ) -> Worker:
        """A worker said it is ready, was given a job, or went away."""
        with self._write() as (s, _added):
            worker = self._worker(s, name)
            if ready is not None:
                worker.ready, worker.ready_at = ready, self.clock()
            if state == "idle" and worker.state != "idle":
                worker.idle_since = self.clock()
            worker.state, worker.job_id = state, job_id
            return worker

    # Results, the ledger and the event log

    def result(self, result_id: str) -> dict:
        with self.sessions() as s:
            found = s.get(Result, result_id)
            if found is None:
                raise NotFound(f"no result {result_id}")
            return found.document

    def ledger(self) -> list[ledger_rules.Entry]:
        with self.sessions() as s:
            rows = s.scalars(select(LedgerEntry).order_by(LedgerEntry.seq)).all()
            return [
                ledger_rules.Entry(
                    seq=r.seq,
                    record_hash=r.record_hash,
                    prev_entry_hash=r.prev_entry_hash,
                    time=r.time,
                )
                for r in rows
            ]

    def events_after(self, seq: int = 0, limit: int = 500) -> list[dict]:
        with self.sessions() as s:
            rows = s.scalars(
                select(Event).where(Event.seq > seq).order_by(Event.seq).limit(limit)
            ).all()
            return [event_dict(e) for e in rows]

    # Inside

    def _job(self, s: Session, job_id: str) -> Job:
        job = s.get(Job, job_id)
        if job is None:
            raise NotFound(f"no job {job_id}")
        return job

    def _worker(self, s: Session, name: str) -> Worker:
        worker = s.get(Worker, name)
        if worker is None:
            raise NotFound(f"no worker {name}")
        return worker

    def _held(self, s: Session, job_id: str, attempt: int, worker: str) -> Job:
        job = self._job(s, job_id)
        if job.state != "running" or job.attempt != attempt or job.worker != worker:
            log.warning(
                "dropped a report from %s about job %s attempt %s: the job is %s, "
                "attempt %s, on %s",
                worker,
                job_id,
                attempt,
                job.state,
                job.attempt,
                job.worker,
            )
            raise StaleReport(f"{worker} does not hold job {job_id} attempt {attempt}")
        return job

    def _check(
        self, s: Session, job: Job, outcome: str, document: dict | None, files: dict[str, Path]
    ) -> list[str]:
        if not document:
            return ["no result document"]
        problems = check_result(document, files, all_files=True)
        if document.get("job_id") != job.id:
            problems.append(f"the result names job {document.get('job_id')}, not {job.id}")
        if document.get("question") != job.question:
            problems.append(f"the result answers {document.get('question')}, not {job.question}")
        if s.scalar(select(Result.id).where(Result.record_hash == document.get("record_hash"))):
            problems.append("a result with this record hash is already recorded")
        said = document.get("provenance", {}).get("execution", {}).get("outcome")
        if said != outcome:
            problems.append(f"the result's provenance says {said}, the report {outcome}")
        return problems

    def _record_result(self, s: Session, job: Job, outcome: str, document: dict) -> Result:
        summary = document["summary"]
        cs = summary.get("cell_symmetry") or {}
        result = Result(
            id=document["result_id"],
            job_id=job.id,
            attempt=job.attempt,
            dataset_id=job.dataset_id,
            question=job.question,
            outcome=outcome,
            record_hash=document["record_hash"],
            created=self.clock(),
            document=document,
            space_group_number=(cs.get("space_group") or {}).get("number"),
            d_high=(summary.get("resolution") or {}).get("d_high"),
            percent_possible=((summary.get("statistics") or {}).get("overall") or {}).get(
                "percent_possible"
            ),
            negative_reason=(summary.get("negative") or {}).get("reason"),
        )
        s.add(result)
        job.result_id = result.id
        last = s.scalar(select(LedgerEntry).order_by(LedgerEntry.seq.desc()).limit(1))
        entry = ledger_rules.Entry(
            seq=last.seq + 1 if last else 1,
            record_hash=result.record_hash,
            prev_entry_hash=last.entry_hash if last else None,
            time=self.clock(),
        )
        s.add(LedgerEntry(**asdict(entry), entry_hash=entry.entry_hash))
        return result

    def _cancel_waiting(self, s: Session, added: list, ended: Job) -> None:
        """Jobs waiting on one that will not succeed cannot run (section 9)."""
        for job in s.scalars(
            select(Job).where(Job.waits_for == ended.id, Job.state == "queued")
        ).all():
            job.state, job.ended_at = "cancelled", self.clock()
            job.reason = f"the job it waits for, {ended.id}, ended {ended.state}"
            self._event(
                s, added, "job.finished", job=job, outcome="cancelled", reason=job.reason, step=None
            )
            self._cancel_waiting(s, added, job)


def event_dict(event: Event) -> dict:
    return {
        "seq": event.seq,
        "at": event.at,
        "kind": event.kind,
        "dataset_id": event.dataset_id,
        "job_id": event.job_id,
        **event.body,
    }
