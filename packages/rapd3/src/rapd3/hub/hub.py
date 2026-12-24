"""The hub's record of datasets, jobs and results, and every change to them.

Each method is one transaction: the change, and the event that announces it,
are written together or not at all, so the event log never says something the
record does not hold (section 10 of the signalling note). Listeners (the
`events` stream, Server-Sent Events) are told after the commit. A transaction's
work is a function, which the store may run again if MongoDB asks it to.

Every report from a worker names the job and its attempt, and is taken only from
the worker holding that attempt; anything else is a `StaleReport`. A report
repeated after it was recorded is the same report, and changes nothing (section 7).
"""

import hashlib
import logging
import secrets
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TypeVar

from pydantic import ValidationError
from pymongo import ASCENDING, DESCENDING

from rapd3.contract import ledger as ledger_rules
from rapd3.contract.result import check_result, first_error
from rapd3.contract.summaries import validate_summary
from rapd3.hub import overview, signals, timeline
from rapd3.hub.connectors import Connectors
from rapd3.hub.entry import Entry
from rapd3.hub.errors import (
    BadSettings,
    Conflict,
    JobStateError,
    NotFound,
    StaleReport,
)
from rapd3.hub.members import Members
from rapd3.hub.models import (
    Anticipation,
    Dataset,
    Event,
    Job,
    LedgerEntry,
    Location,
    ProjectFile,
    Result,
    Sample,
    Session,
    Worker,
    oid,
)
from rapd3.hub.pictures import Pictures
from rapd3.hub.records import Records
from rapd3.hub.shares import Shares
from rapd3.hub.store import Store, Tx
from rapd3.ids import new_id
from rapd3.runner.pipeline import find_pipeline, needs, required
from rapd3.runner.pipeline import time_limit_s as pipeline_time_limit

log = logging.getLogger(__name__)

JOB_STATES = ("queued", "running", "succeeded", "negative", "failed", "lost", "cancelled")
FINAL = frozenset(JOB_STATES[2:])
ANSWERS = frozenset({"succeeded", "negative"})
# A worker's report on a job it stopped because it was stopping itself: dispatch
# queues the job again (the worker's INTERRUPTED).
INTERRUPTED = "interrupted"

T = TypeVar("T")

PROJECT_FILE_KINDS = frozenset({"model", "sequence", "free_set", "other"})

# What a dataset's events carry of its meta.
EVENT_META = ("beamline", "series_unique_id", "expected_frames", "frames_written")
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


def _at(storage, key, *, original: bool | None = None) -> dict:
    """A filter for datasets with a location."""
    where: dict = {"storage": storage, "key": key}
    if original is not None:
        where["original"] = original
    return {"locations": {"$elemMatch": where}}


class Hub:
    def __init__(
        self,
        store: Store,
        *,
        clock: Callable[[], str] = _now,
        pipelines: Callable[[str], type] = find_pipeline,
        project_id: str | None = None,
    ):
        self.store = store
        self.find_pipeline = pipelines
        # Every dataset's project, until datasets and projects are records (M2)
        self.project_id = project_id
        self.clock = clock
        self.listeners: list[Callable[[dict], None]] = []
        self.records = Records(self)  # people and samples
        self.connectors = Connectors(self)  # the systems some of them live in
        self.members = Members(self)  # and who is in each group
        self.pictures = Pictures(self)  # of the crystals, from the beamlines
        self.entry = Entry(self)  # many of them together, as from a sample sheet
        self.shares = Shares(self)  # links to results, for people with no account

    # Transactions and events

    def _write(self, body: Callable[[Tx], T]) -> T:
        value, events = self.store.write(body)
        for event in events:
            out = event_dict(event)
            for listener in self.listeners:
                try:
                    listener(out)
                except Exception:  # a listener's fault never undoes the record
                    log.exception("event listener failed on event %s", event.seq)
        return value

    def _read(self, body: Callable[[Tx], T]) -> T:
        return self.store.read(body)

    def _event(
        self,
        tx: Tx,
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
            seq=tx.next_seq("events"),
            at=self.clock(),
            kind=kind,
            dataset_id=dataset_id,
            job_id=job.id if job else None,
            body=body,
        )
        tx.insert(event)
        tx.events.append(event)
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

        def body(tx: Tx) -> tuple[Dataset, bool]:
            found = None
            if source and source_dataset_id:
                found = tx.find_one(
                    Dataset, {"source": source, "source_dataset_id": source_dataset_id}
                )
            if found is None:
                found = tx.find_one(Dataset, _at(storage, key, original=True))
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
                locations=[Location(storage=storage, key=key, original=True, added=now)],
            )
            tx.add(dataset)
            self.connectors.want(tx, dataset.meta)
            self._event(
                tx,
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

        return self._write(body)

    def datasets(self, limit: int = 100) -> list[Dataset]:
        """The newest datasets, oldest of them first."""
        found = self._read(
            lambda tx: tx.find(
                Dataset, sort=[("created", DESCENDING), ("id", DESCENDING)], limit=limit
            )
        )
        return found[::-1]

    def find_datasets(
        self,
        *,
        state: str | None = None,
        beamline: str | None = None,
        session_id: str | None = None,
        sample_id: str | None = None,
        project_id: str | None = None,
        kind: str | None = None,
        since: str | None = None,
        before: str | None = None,
        limit: int = 50,
        groups: Collection[str] | None = None,
    ) -> list[Dataset]:
        """Datasets, newest first, filtered as asked. `since` is a time, as `created`
        is written; `before` a dataset id, for the next page: only datasets after it
        in this order are given. `groups`: only those of these groups' sessions."""
        clauses: list[dict] = []
        if state:
            clauses.append({"state": state})
        if beamline:
            clauses.append({"meta.beamline": beamline})
        if session_id:
            clauses.append({"meta.session_id": session_id})
        if sample_id:
            clauses.append({"meta.sample_id": sample_id})
        if kind:
            clauses.append({"kind": kind})
        if since:
            clauses.append({"created": {"$gte": since}})

        def body(tx: Tx) -> list[Dataset]:
            where = list(clauses)
            if project_id:  # a dataset is a project's by its sample
                samples = [s.id for s in tx.find(Sample, {"project_id": project_id})]
                where.append({"meta.sample_id": {"$in": samples}})
            if groups is not None:
                sessions = tx.find(Session, {"group_id": {"$in": sorted(groups)}})
                where.append({"meta.session_id": {"$in": [s.id for s in sessions]}})
            if before:
                last = tx.get(Dataset, before)
                if last is None:
                    raise NotFound(f"no dataset {before}")
                where.append(
                    {
                        "$or": [
                            {"created": {"$lt": last.created}},
                            {"created": last.created, "_id": {"$lt": oid(last.id)}},
                        ]
                    }
                )
            return tx.find(
                Dataset,
                {"$and": where} if where else {},
                sort=[("created", DESCENDING), ("id", DESCENDING)],
                limit=limit,
            )

        return self._read(body)

    def dataset_processing(self, dataset_id: str) -> dict:
        """A dataset with every job on it, oldest first, each with its result's key
        figures, and which later jobs took that result as an input (as DIMPLE takes
        a reduction's merged data)."""

        def body(tx: Tx) -> dict:
            dataset = tx.get(Dataset, dataset_id)
            if dataset is None:
                raise NotFound(f"no dataset {dataset_id}")
            jobs = tx.find(
                Job,
                {"dataset_id": dataset_id},
                sort=[("queued_at", ASCENDING), ("id", ASCENDING)],
            )
            ids = [j.result_id for j in jobs if j.result_id]
            results = {r.id: r for r in tx.find(Result, {"id": {"$in": ids}})} if ids else {}
            superseded = {
                r.document["supersedes"]: r.id
                for r in results.values()
                if r.document.get("supersedes")
            }
            return {
                "dataset": dataset,
                "jobs": jobs,
                "results": results,
                "superseded": superseded,
            }

        return self._read(body)

    def datasets_processing(self, **asked) -> list[dict]:
        """`find_datasets`, each with its processing as `dataset_processing` gives it."""
        datasets = self.find_datasets(**asked)
        return self._read(lambda tx: overview.with_processing(tx, datasets))

    def timeline(self, session_id: str, most: int) -> list[dict]:
        """A session's crystals and what was collected from them (`timeline.py`)."""
        return self._read(lambda tx: timeline.read(tx, session_id, most))

    def status(self) -> dict:
        """Every beamline now, and what needs attention."""
        return self._read(lambda tx: overview.status(tx, self.clock()))

    def queue(self) -> dict:
        """The queue in the order it is given out, and the last day's jobs without a result."""
        now = self.clock()
        return {"at": now} | self._read(lambda tx: overview.queue(tx, now))

    def event_head(self) -> int:
        """The newest event's place in the log, 0 if there is none: read before a
        page's state, so that following the log from it misses nothing."""
        newest = self._read(lambda tx: tx.find_one(Event, {}, sort=[("seq", DESCENDING)]))
        return newest.seq if newest else 0

    def dataset(self, dataset_id: str) -> Dataset:
        found = self._read(lambda tx: tx.get(Dataset, dataset_id))
        if found is None:
            raise NotFound(f"no dataset {dataset_id}")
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

        def write(tx: Tx) -> str:
            if state in ("anticipated", "withdrawn"):
                return self._anticipation(tx, body, source, source_id)
            storage, key = body["storage"], body["files"][0]
            dataset = self._signalled(tx, source, source_id, storage, key)
            if dataset is not None and _another(dataset, source, source_id):
                # One dataset holds a path; another collection's data is not its.
                reason = (
                    f"{storage}:{key} holds dataset {dataset.id} of {dataset.source} "
                    f"{dataset.source_dataset_id}, another collection"
                )
                self._event(
                    tx,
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
                    tx, source, source_id, body.get("sender_ref"), storage, key
                )
                if early is not None:
                    meta["anticipated_at"] = early.received
                    tx.delete(early)
                dataset = Dataset(
                    id=new_id(),
                    created=self.clock(),
                    source=source,
                    source_dataset_id=source_id,
                    kind=body["kind"],
                    state=signals.DATASET_STATE[state],
                    meta=meta,
                    locations=[
                        Location(storage=storage, key=key, original=True, added=self.clock())
                    ],
                )
                tx.add(dataset)
                self.connectors.want(tx, dataset.meta)
                self._dataset_event(tx, dataset, state)
                return f"new dataset {dataset.id}, {dataset.state}"
            return self._advance(tx, dataset, state, meta, storage, key)

        return self._write(write)

    def _signalled(self, tx: Tx, source, source_id, storage, key) -> Dataset | None:
        if source and source_id:
            found = tx.find_one(Dataset, {"source": source, "source_dataset_id": source_id})
            if found is not None:
                return found
        return tx.find_one(Dataset, _at(storage, key, original=True))

    def _advance(
        self, tx: Tx, dataset: Dataset, state: str, meta: dict, storage: str, key: str
    ) -> str:
        """A later signal for a dataset the hub holds: the state moves on, or the
        signal is dropped as behind it (section 3.3). The file a closing signal names
        replaces the one expected before it was written."""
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
        original = next(loc for loc in dataset.locations if loc.original)
        moved = (original.storage, original.key) != (storage, key)
        if state in ("complete", "aborted") and moved:
            holder = tx.find_one(Dataset, _at(storage, key))
            if holder is None:
                dataset.locations = [
                    Location(storage=storage, key=key, original=True, added=self.clock())
                    if loc.original
                    else loc
                    for loc in dataset.locations
                ]
            elif holder.id != dataset.id:
                log.warning("dataset %s: its file is dataset %s's", dataset.id, holder.id)
        dataset.meta = was | meta
        dataset.state = signals.DATASET_STATE[state]
        self._dataset_event(tx, dataset, state, corrected=now == "aborted" or None)
        return f"dataset {dataset.id}: {now} -> {dataset.state}"

    def _dataset_event(self, tx: Tx, dataset: Dataset, state: str, **extra) -> None:
        location = next(loc for loc in dataset.locations if loc.original)
        kind = {"started": "dataset.collecting"}.get(state, f"dataset.{state}")
        meta = dataset.meta or {}
        self._event(
            tx,
            kind,
            dataset_id=dataset.id,
            dataset_kind=dataset.kind,
            storage=location.storage,
            key=location.key,
            source=dataset.source,
            source_dataset_id=dataset.source_dataset_id,
            via="signal",
            **{k: meta[k] for k in EVENT_META if k in meta},
            **{k: v for k, v in extra.items() if v is not None},
        )

    def _anticipated(
        self, tx: Tx, source, source_id, sender_ref, storage, key
    ) -> Anticipation | None:
        """The anticipation a signal fulfils or withdraws: by the source's id, by the
        planned path, or by `sender_ref` (section 3.1)."""
        tests = []
        if source and source_id:
            tests.append({"source": source, "source_dataset_id": source_id})
        if storage and key:
            tests.append({"storage": storage, "key": key})
        if sender_ref:
            tests.append({"sender_ref": sender_ref})
        for test in tests:
            found = tx.find_one(Anticipation, test, sort=[("received", ASCENDING)])
            if found is not None and not _another(found, source, source_id):
                return found
        return None

    def _anticipation(self, tx: Tx, body: dict, source, source_id) -> str:
        storage = body.get("storage")
        key = (body.get("files") or [None])[0]
        sender_ref = body.get("sender_ref")
        early = self._anticipated(tx, source, source_id, sender_ref, storage, key)
        if body["state"] == "withdrawn":
            if early is None:
                return "dropped: withdrawn, but nothing was anticipated"
            tx.delete(early)
            self._event(
                tx,
                "dataset.withdrawn",
                anticipation=early.id,
                sender_ref=early.sender_ref,
                reason=body.get("reason") or "withdrawn by its sender",
            )
            return f"anticipation {early.id} withdrawn"
        if early is not None:
            return f"dropped: anticipation {early.id} already known"
        if source and source_id and self._signalled(tx, source, source_id, storage, key):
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
        tx.add(early)
        self._event(
            tx,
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
        return self._read(
            lambda tx: tx.find(Anticipation, sort=[("received", ASCENDING), ("id", ASCENDING)])
        )

    def expire_anticipations(self) -> int:
        """Withdraw each anticipated dataset whose time has passed with no `started`."""
        now = self.clock()

        def body(tx: Tx) -> int:
            gone = tx.find(Anticipation, {"expires": {"$lt": now}})
            for early in gone:
                tx.delete(early)
                self._event(
                    tx,
                    "dataset.withdrawn",
                    anticipation=early.id,
                    sender_ref=early.sender_ref,
                    reason="expired: collecting never started",
                )
            return len(gone)

        return self._write(body)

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
        time_limit_s: float | None = None,
        inputs: list[dict] | None = None,
        supersedes: str | None = None,
    ) -> Job:
        """A job, its settings and inputs checked against the pipeline's before it is queued.

        `inputs` are the files the pipeline needs besides images, each named `as` for
        what it needs: `{"as", "kind": "result", "job_id", "role"}` or `{"as", "kind":
        "project_file", "project_id", "name"}`. A result input from a job not yet
        finished makes this job wait for it; the job's dataset is then that job's.
        `time_limit_s` is the pipeline's own unless given.
        `supersedes` is a wrong result this job is run to correct (ADR 0007): one on the
        same dataset, answering the same question, that nothing has corrected yet.
        """
        declared = self.find_pipeline(pipeline)
        settings = dict(settings or {})
        try:
            declared.Settings.model_validate(settings)
        except ValidationError as error:
            raise BadSettings(f"{pipeline}: {first_error(error)}") from None
        given = [dict(i) for i in inputs or []]

        def body(tx: Tx) -> Job:
            checked = [dict(i) for i in given]
            waits, dataset = self._check_inputs(
                tx, declared, checked, waits_for=waits_for, dataset_id=dataset_id
            )
            if dataset is not None and tx.get(Dataset, dataset) is None:
                raise NotFound(f"no dataset {dataset}")
            if supersedes is not None:
                self._check_superseded(tx, supersedes, dataset, declared.question)
            if waits is not None:
                before = tx.get(Job, waits)
                if before is None:
                    raise NotFound(f"no job {waits}")
                if before.state in FINAL and before.state != "succeeded":
                    raise JobStateError(f"job {waits} has ended {before.state}")
            job = Job(
                id=new_id(),
                dataset_id=dataset,
                question=declared.question,
                pipeline=declared.name,
                settings=settings,
                requester=requester,
                priority=priority,
                standard=standard,
                state="queued",
                attempt=1,
                waits_for=waits,
                time_limit_s=time_limit_s or pipeline_time_limit(declared),
                queued_at=self.clock(),
                inputs=checked or None,
                supersedes=supersedes,
            )
            tx.add(job)
            said = {"supersedes": supersedes} if supersedes else {}
            self._event(tx, "job.queued", job=job, priority=priority, waits_for=waits, **said)
            return job

        return self._write(body)

    def _check_superseded(
        self, tx: Tx, result_id: str, dataset_id: str | None, question: str
    ) -> None:
        """Whether a job on this dataset and question may correct that result."""
        wrong = tx.get(Result, result_id)
        if wrong is None:
            raise NotFound(f"no result {result_id}")
        if wrong.dataset_id != dataset_id or wrong.question != question:
            raise JobStateError(
                f"result {result_id} answers {wrong.question} on dataset {wrong.dataset_id}, "
                f"not {question} on {dataset_id}"
            )
        by = tx.find_one(Result, {"document.supersedes": result_id})
        if by is not None:
            raise JobStateError(f"result {result_id} is already superseded, by {by.id}")

    def _check_inputs(
        self,
        tx: Tx,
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
                before = tx.get(Job, item.get("job_id") or "")
                if before is None:
                    raise NotFound(f"no job {item.get('job_id')}")
                if before.state == "succeeded":
                    document = tx.get(Result, before.result_id).document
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
                if self._project_file(tx, item.get("project_id"), item.get("name")) is None:
                    raise NotFound(
                        f"no file {item.get('name')!r} in project {item.get('project_id')}"
                    )
            for key in [k for k in item if k not in _INPUT_KEYS]:
                item.pop(key)
        return waits_for, dataset_id

    def resolved_inputs(self, job: Job) -> list[dict]:
        """The job's inputs as its offer carries them: each file with its sha256 and size,
        and a result's record hash and where the result says the file is."""

        def body(tx: Tx) -> list[dict]:
            out = []
            for item in job.inputs or []:
                if item["kind"] == "result":
                    before = tx.get(Job, item["job_id"])
                    result = tx.get(Result, before.result_id) if before.result_id else None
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
                    pf = self._project_file(tx, item["project_id"], item["name"])
                    out.append(item | {"sha256": pf.sha256, "size": pf.size})
            return out

        return self._read(body)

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

        def body(tx: Tx) -> tuple[ProjectFile, bool]:
            if goes_with is not None and self._project_file(tx, project_id, goes_with) is None:
                raise NotFound(f"no file {goes_with!r} in project {project_id}")
            found = self._project_file(tx, project_id, name)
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
                id=new_id(),
                project_id=project_id,
                name=name,
                kind=kind,
                sha256=sha256,
                size=size,
                added=self.clock(),
                goes_with=goes_with,
            )
            tx.add(record)
            self._event(
                tx,
                "project.file_added",
                project_id=project_id,
                name=name,
                kind=kind,
                sha256=sha256,
                goes_with=goes_with,
            )
            return record, True

        return self._write(body)

    def note(self, kind: str, /, *, dataset_id: str | None = None, **body) -> None:
        """Record an event that changes no record, such as a planner rule's failure."""
        self._write(lambda tx: self._event(tx, kind, dataset_id=dataset_id, **body))

    def project_file(self, project_id: str, name: str) -> ProjectFile:
        found = self._read(lambda tx: self._project_file(tx, project_id, name))
        if found is None:
            raise NotFound(f"no file {name!r} in project {project_id}")
        return found

    def project_files(self, project_id: str) -> list[ProjectFile]:
        return self._read(
            lambda tx: tx.find(
                ProjectFile,
                {"project_id": project_id},
                sort=[("added", ASCENDING), ("name", ASCENDING)],
            )
        )

    def job(self, job_id: str) -> Job:
        return self._read(lambda tx: self._job(tx, job_id))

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
        query: dict = {}
        if state:
            query["state"] = state
        if waits_for:
            query["waits_for"] = waits_for
        if dataset_id:
            query["dataset_id"] = dataset_id
        return self._read(
            lambda tx: tx.find(
                Job, query, sort=[("queued_at", DESCENDING), ("id", DESCENDING)], limit=limit
            )
        )

    def ready_jobs(self) -> list[Job]:
        """Queued jobs that can start now, most important first, then oldest first."""

        def body(tx: Tx) -> list[Job]:
            jobs = tx.find(
                Job,
                {"state": "queued"},
                sort=[("priority", DESCENDING), ("queued_at", ASCENDING), ("id", ASCENDING)],
            )
            waited = sorted({j.waits_for for j in jobs if j.waits_for})
            done = {j.id for j in tx.find(Job, {"id": {"$in": waited}, "state": "succeeded"})}
            return [j for j in jobs if j.waits_for is None or j.waits_for in done]

        return self._read(body)

    def start_job(self, job_id: str, worker: str) -> Job:
        """The job is given to a worker (its offer is on the worker's stream)."""

        def body(tx: Tx) -> Job:
            job = self._job(tx, job_id)
            if job.state != "queued":
                raise JobStateError(f"job {job_id} is {job.state}, not queued")
            if job.waits_for and tx.get(Job, job.waits_for).state != "succeeded":
                raise JobStateError(f"job {job_id} waits for {job.waits_for}")
            job.state, job.worker, job.started_at = "running", worker, self.clock()
            job.waiting = None
            self._event(tx, "job.started", job=job, worker=worker)
            return job

        return self._write(body)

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

        def body(tx: Tx) -> Job:
            job = self._held(tx, job_id, attempt, worker)
            said = {"step": step, "status": status, "summary_partial": None, "problem": None}
            if partial is not None:
                try:
                    validate_summary(f"{job.question}/1", partial, partial=True)
                    job.partial, said["summary_partial"] = partial, partial
                except (ValidationError, ValueError) as error:
                    said["problem"] = first_error(error)
            job.step = step
            self._event(tx, "job.step", job=job, **said)
            return job

        return self._write(body)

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

        def body(tx: Tx) -> Job:
            ends, at, why = outcome, step, reason
            job = self._job(tx, job_id)
            if job.state in FINAL and job.attempt == attempt and job.worker == worker:
                return job  # the same report again; the worker missed `job.recorded`
            job = self._held(tx, job_id, attempt, worker)
            said: dict = {"outcome": ends}
            if ends in ANSWERS:
                problems = self._check(tx, job, ends, document, files or {})
                if problems:
                    ends, at, why = "failed", "result", "; ".join(problems)
                    said = {"outcome": ends}
                else:
                    result = self._record_result(tx, job, ends, document)
                    said |= {
                        "result_id": result.id,
                        "record_hash": result.record_hash,
                        "summary": document["summary"],
                        "files": [
                            {k: f[k] for k in ("role", "name", "sha256", "size")}
                            for f in document["files"]
                        ],
                    }
            if ends not in ANSWERS:
                job.step, job.reason = at or job.step, why
                said |= {"step": job.step, "reason": why}
            job.state, job.ended_at, job.cancel_requested = ends, self.clock(), None
            self._event(tx, "job.finished", job=job, **said)
            if ends != "succeeded":
                self._cancel_waiting(tx, job)
            return job

        return self._write(body)

    def mark_lost(self, job_id: str, attempt: int, *, retry: bool, why: str) -> Job:
        """The worker stopped answering: queue the job once more as a new attempt, or end it."""

        def body(tx: Tx) -> Job:
            job = self._job(tx, job_id)
            if job.state != "running" or job.attempt != attempt:
                raise JobStateError(f"job {job_id} attempt {attempt} is not running")
            worker = job.worker
            if retry:
                job.state, job.attempt = "queued", job.attempt + 1
                job.worker = job.started_at = job.step = job.partial = None
            else:
                job.state, job.ended_at, job.reason = "lost", self.clock(), why
            self._event(
                tx,
                "job.lost",
                job=job,
                lost_attempt=attempt,
                worker=worker,
                requeued=retry,
                reason=why,
            )
            if not retry:
                self._cancel_waiting(tx, job)
            return job

        return self._write(body)

    def cancel_job(self, job_id: str, reason: str, *, by: str) -> Job:
        """Cancel a job. One already with a worker is only asked to stop.

        For a running job this sets `cancel_requested`; the caller sends `job.cancel`
        to its worker, whose `job.finished` with outcome `cancelled` ends it, or
        `cancel_unanswered` does after the grace period (section 9).
        """

        def body(tx: Tx) -> Job:
            job = self._job(tx, job_id)
            if job.state in FINAL:
                raise JobStateError(f"job {job_id} has already ended {job.state}")
            if job.state == "running":
                job.cancel_requested = f"{reason} (by {by})"
                return job
            job.state, job.ended_at, job.reason = "cancelled", self.clock(), f"{reason} (by {by})"
            self._event(
                tx, "job.finished", job=job, outcome="cancelled", reason=job.reason, step=None
            )
            self._cancel_waiting(tx, job)
            return job

        return self._write(body)

    def cancel_unanswered(self, job_id: str) -> Job:
        """The worker did not answer a cancel in time: the job is cancelled without it."""

        def body(tx: Tx) -> Job:
            job = self._job(tx, job_id)
            if job.state != "running" or not job.cancel_requested:
                raise JobStateError(f"job {job_id} is not being cancelled")
            job.state, job.ended_at = "cancelled", self.clock()
            job.reason = f"{job.cancel_requested}; the worker did not answer"
            self._event(
                tx,
                "job.finished",
                job=job,
                outcome="cancelled",
                reason=job.reason,
                step=job.step,
            )
            self._cancel_waiting(tx, job)
            return job

        return self._write(body)

    def held(self, job_id: str, attempt: int, worker: str) -> Job:
        """The job, if `worker` holds this attempt of it; otherwise `StaleReport`."""
        return self._read(lambda tx: self._held(tx, job_id, attempt, worker))

    def set_waiting(self, job_id: str, waiting: dict) -> bool:
        """Why no worker has taken a queued job; a `job.waiting` event only when it changes."""

        def body(tx: Tx) -> bool:
            job = self._job(tx, job_id)
            if job.state != "queued" or job.waiting == waiting:
                return False
            job.waiting = waiting
            self._event(tx, "job.waiting", job=job, **waiting)
            return True

        return self._write(body)

    def record_event(self, kind: str, **body) -> dict:
        """An event about no job or dataset, such as `pool.versions_changed`."""
        return event_dict(self._write(lambda tx: self._event(tx, kind, **body)))

    def running_jobs(self) -> list[Job]:
        return self._read(lambda tx: tx.find(Job, {"state": "running"}, sort=[("id", ASCENDING)]))

    # Workers

    def add_worker(self, name: str) -> Worker:
        """A worker the hub will read reports from and offer jobs to."""

        def body(tx: Tx) -> Worker:
            worker = tx.get(Worker, name)
            if worker is None:
                worker = Worker(name=name, added=self.clock(), state="offline")
                tx.add(worker)
            worker.removed = None
            return worker

        return self._write(body)

    def issue_token(self, name: str) -> str:
        """A new HTTP token for the worker, replacing any before; only its hash is kept."""
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode()).hexdigest()

        def body(tx: Tx) -> None:
            self._worker(tx, name).token_hash = digest

        self._write(body)
        return token

    def issue_join(self, name: str, *, ttl_s: float = 86400.0) -> tuple[str, str]:
        """A one-time token by which the worker joins from its own machine, and when
        it expires; adds the worker if it is new. Only the token's hash is kept. It is
        hex, as it is typed after --join, where a leading "-" would be read as an option."""
        token = secrets.token_hex(32)
        expires = (datetime.now(UTC) + timedelta(seconds=ttl_s)).isoformat(timespec="milliseconds")

        def body(tx: Tx) -> None:
            worker = tx.get(Worker, name)
            if worker is None:
                worker = Worker(name=name, added=self.clock(), state="offline")
                tx.add(worker)
            worker.removed = None
            worker.join_hash = hashlib.sha256(token.encode()).hexdigest()
            worker.join_expires = expires

        self._write(body)
        return token, expires

    def redeem_join(self, token: str) -> str:
        """The worker a join token names, once: the token is spent whether or not
        anything after fails. Raises NotFound for a token unknown, spent or expired."""
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = datetime.now(UTC).isoformat(timespec="milliseconds")

        def body(tx: Tx) -> tuple[str | None, bool]:
            worker = tx.find_one(Worker, {"join_hash": digest})
            if worker is None or worker.removed is not None:
                return None, False
            expired = worker.join_expires is not None and worker.join_expires < now
            worker.join_hash, worker.join_expires = None, None
            return worker.name, expired

        name, expired = self._write(body)
        if name is None:
            raise NotFound("no such join token, or it has been used")
        if expired:
            raise NotFound("the join token has expired; ask for a new one")
        return name

    def set_bus_secret(self, name: str, secret_hash: str | None) -> None:
        def body(tx: Tx) -> None:
            self._worker(tx, name).bus_secret_hash = secret_hash

        self._write(body)

    def worker_for_token(self, token: str) -> str | None:
        digest = hashlib.sha256(token.encode()).hexdigest()
        worker = self._read(lambda tx: tx.find_one(Worker, {"token_hash": digest, "removed": None}))
        return worker.name if worker else None

    def remove_worker(self, name: str) -> Worker:
        def body(tx: Tx) -> Worker:
            worker = self._worker(tx, name)
            worker.removed, worker.state, worker.token_hash = self.clock(), "offline", None
            worker.bus_secret_hash = None
            worker.join_hash = worker.join_expires = None
            return worker

        return self._write(body)

    def workers(self, *, include_removed: bool = False) -> list[Worker]:
        query = {} if include_removed else {"removed": None}
        return self._read(lambda tx: tx.find(Worker, query, sort=[("name", ASCENDING)]))

    def worker(self, name: str) -> Worker:
        return self._read(lambda tx: self._worker(tx, name))

    def set_worker(
        self, name: str, state: str, *, ready: dict | None = None, job_id: str | None = None
    ) -> Worker:
        """A worker said it is ready, was given a job, or went away."""

        def body(tx: Tx) -> Worker:
            worker = self._worker(tx, name)
            if ready is not None:
                worker.ready, worker.ready_at = ready, self.clock()
            if state == "idle" and worker.state != "idle":
                worker.idle_since = self.clock()
            worker.state, worker.job_id = state, job_id
            return worker

        return self._write(body)

    # Results, the ledger and the event log

    def result(self, result_id: str) -> dict:
        found = self._read(lambda tx: tx.get(Result, result_id))
        if found is None:
            raise NotFound(f"no result {result_id}")
        return found.document

    def result_context(self, result_id: str) -> dict:
        """What a result's page shows beside the document: the result's record, the
        job that made it, its dataset (none for a result made without one), and its
        entry in the ledger."""

        def body(tx: Tx) -> dict:
            result = tx.get(Result, result_id)
            if result is None:
                raise NotFound(f"no result {result_id}")
            job = tx.get(Job, result.job_id)
            dataset = tx.get(Dataset, result.dataset_id) if result.dataset_id else None
            entry = tx.find_one(LedgerEntry, {"record_hash": result.record_hash})
            by = tx.find_one(Result, {"document.supersedes": result.id})
            return {
                "result": result,
                "job": job,
                "dataset": dataset,
                "ledger": entry,
                "superseded_by": by.id if by else None,
            }

        return self._read(body)

    def ledger(self) -> list[ledger_rules.Entry]:
        rows = self._read(lambda tx: tx.find(LedgerEntry, sort=[("seq", ASCENDING)]))
        return [
            ledger_rules.Entry(
                seq=r.seq,
                record_hash=r.record_hash,
                prev_entry_hash=r.prev_entry_hash,
                time=r.time,
            )
            for r in rows
        ]

    def events_after(
        self,
        seq: int = 0,
        limit: int = 500,
        *,
        dataset_id: str | None = None,
        job_id: str | None = None,
    ) -> list[dict]:
        """Events after `seq`, oldest first; only a dataset's or a job's, if asked."""
        query: dict = {"seq": {"$gt": seq}}
        if dataset_id:
            query["dataset_id"] = dataset_id
        if job_id:
            query["job_id"] = job_id
        rows = self._read(lambda tx: tx.find(Event, query, sort=[("seq", ASCENDING)], limit=limit))
        return [event_dict(e) for e in rows]

    # Inside

    def _job(self, tx: Tx, job_id: str) -> Job:
        job = tx.get(Job, job_id)
        if job is None:
            raise NotFound(f"no job {job_id}")
        return job

    def _worker(self, tx: Tx, name: str) -> Worker:
        worker = tx.get(Worker, name)
        if worker is None:
            raise NotFound(f"no worker {name}")
        return worker

    def _project_file(self, tx: Tx, project_id, name) -> ProjectFile | None:
        return tx.find_one(ProjectFile, {"project_id": project_id, "name": name})

    def _held(self, tx: Tx, job_id: str, attempt: int, worker: str) -> Job:
        job = self._job(tx, job_id)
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
        self, tx: Tx, job: Job, outcome: str, document: dict | None, files: dict[str, Path]
    ) -> list[str]:
        if not document:
            return ["no result document"]
        problems = check_result(document, files, all_files=True)
        if document.get("job_id") != job.id:
            problems.append(f"the result names job {document.get('job_id')}, not {job.id}")
        if document.get("question") != job.question:
            problems.append(f"the result answers {document.get('question')}, not {job.question}")
        if tx.exists(Result, {"record_hash": document.get("record_hash")}):
            problems.append("a result with this record hash is already recorded")
        if document.get("supersedes") != job.supersedes:
            problems.append(
                f"the result supersedes {document.get('supersedes')}, the job {job.supersedes}"
            )
        elif job.supersedes and tx.exists(Result, {"document.supersedes": job.supersedes}):
            problems.append(f"result {job.supersedes} is already superseded")
        said = document.get("provenance", {}).get("execution", {}).get("outcome")
        if said != outcome:
            problems.append(f"the result's provenance says {said}, the report {outcome}")
        return problems

    def _record_result(self, tx: Tx, job: Job, outcome: str, document: dict) -> Result:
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
        tx.add(result)
        job.result_id = result.id
        last = tx.find_one(LedgerEntry, {}, sort=[("seq", DESCENDING)])
        entry = ledger_rules.Entry(
            seq=last.seq + 1 if last else 1,
            record_hash=result.record_hash,
            prev_entry_hash=last.entry_hash if last else None,
            time=self.clock(),
        )
        tx.add(
            LedgerEntry(
                seq=entry.seq,
                record_hash=entry.record_hash,
                prev_entry_hash=entry.prev_entry_hash,
                time=entry.time,
                entry_hash=entry.entry_hash,
            )
        )
        return result

    def _cancel_waiting(self, tx: Tx, ended: Job) -> None:
        """Jobs waiting on one that will not succeed cannot run (section 9)."""
        for job in tx.find(Job, {"waits_for": ended.id, "state": "queued"}):
            job.state, job.ended_at = "cancelled", self.clock()
            job.reason = f"the job it waits for, {ended.id}, ended {ended.state}"
            self._event(
                tx, "job.finished", job=job, outcome="cancelled", reason=job.reason, step=None
            )
            self._cancel_waiting(tx, job)


def event_dict(event: Event) -> dict:
    return {
        "seq": event.seq,
        "at": event.at,
        "kind": event.kind,
        "dataset_id": event.dataset_id,
        "job_id": event.job_id,
        **event.body,
    }
