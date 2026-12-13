"""The hub's HTTP interface: JSON, described by OpenAPI at `/openapi.json` (rebuild note, 5.3).

For people, the page and the command line: datasets, jobs, results and their
files, the ledger, and the event log, read in pages (`GET /events?after=`) or
followed live with Server-Sent Events (`GET /events/stream`), resuming from
`Last-Event-ID`. For workers: uploading a result's files, with the worker's own
token, good only for the job it holds (ADR 0014).

Sign-in is not here yet, so the hub listens on localhost only (decision 36):
anyone who can reach it is someone on this machine.
"""

import asyncio
import shutil
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from rapd3 import __version__
from rapd3.contract import ledger as ledger_rules
from rapd3.contract.result import file_sha256
from rapd3.hub.files import held_path, resolve
from rapd3.hub.hub import BadSettings, Hub, JobStateError, NotFound
from rapd3.hub.models import Dataset, Job, Worker

PING_S = 15.0


class NewDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    storage: str = Field(min_length=1)
    key: str = Field(min_length=1)
    source: str | None = None
    source_dataset_id: str | None = None
    kind: str = "run"
    first: int | None = None
    last: int | None = None


class NewJob(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pipeline: str
    dataset_id: str | None = None
    settings: dict = Field(default_factory=dict)
    priority: int = 0
    standard: bool = False
    waits_for: str | None = None
    time_limit_s: float = 3600.0
    requester: dict = Field(default_factory=lambda: {"kind": "person", "id": "local"})


class Cancel(BaseModel):
    reason: str = "cancelled"
    by: str = "local"


def dataset_dict(d: Dataset) -> dict:
    return {
        "dataset_id": d.id,
        "created": d.created,
        "source": d.source,
        "source_dataset_id": d.source_dataset_id,
        "kind": d.kind,
        "state": d.state,
        "first": d.first,
        "last": d.last,
        "locations": [
            {"storage": loc.storage, "key": loc.key, "original": loc.original, "added": loc.added}
            for loc in d.locations
        ],
    }


JOB_FIELDS = (
    "dataset_id",
    "question",
    "pipeline",
    "settings",
    "requester",
    "priority",
    "standard",
    "state",
    "attempt",
    "worker",
    "waits_for",
    "time_limit_s",
    "cancel_requested",
    "queued_at",
    "started_at",
    "ended_at",
    "step",
    "reason",
    "partial",
    "result_id",
)


def job_dict(j: Job) -> dict:
    return {"job_id": j.id} | {k: getattr(j, k) for k in JOB_FIELDS}


def worker_dict(w: Worker) -> dict:
    return {
        "name": w.name,
        "state": w.state,
        "job_id": w.job_id,
        "added": w.added,
        "ready_at": w.ready_at,
        "idle_since": w.idle_since,
        "ready": w.ready,
    }


def make_app(
    hub: Hub, *, storages: dict[str, Path] | None = None, files_root: Path | None = None
) -> FastAPI:
    storages = {k: Path(v) for k, v in (storages or {}).items()}
    app = FastAPI(
        title="rapd3 hub",
        version=__version__,
        description="The record of every dataset, job and result.",
    )

    def found(call, *args, **kw):
        try:
            return call(*args, **kw)
        except NotFound as error:
            raise HTTPException(404, str(error)) from None
        except (JobStateError, BadSettings) as error:
            raise HTTPException(
                409 if isinstance(error, JobStateError) else 422, str(error)
            ) from None
        except LookupError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    # Datasets and jobs

    @app.post("/datasets", status_code=201)
    def add_dataset(new: NewDataset) -> dict:
        dataset, created = hub.add_dataset(**new.model_dump())
        return dataset_dict(dataset) | {"new": created}

    @app.get("/datasets/{dataset_id}")
    def get_dataset(dataset_id: str) -> dict:
        return dataset_dict(found(hub.dataset, dataset_id))

    @app.post("/jobs", status_code=201)
    def queue_job(new: NewJob) -> dict:
        return job_dict(found(hub.queue_job, **new.model_dump()))

    @app.get("/jobs")
    def list_jobs(state: str | None = None, limit: int = Query(100, le=1000)) -> list[dict]:
        return [job_dict(j) for j in hub.jobs(state=state, limit=limit)]

    @app.get("/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        return job_dict(found(hub.job, job_id))

    @app.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, cancel: Cancel | None = None) -> dict:
        cancel = cancel or Cancel()
        return job_dict(found(hub.cancel_job, job_id, cancel.reason, by=cancel.by))

    # Results and their files

    @app.get("/results/{result_id}")
    def get_result(result_id: str) -> dict:
        return found(hub.result, result_id)

    @app.get("/results/{result_id}/files/{name}")
    def get_result_file(result_id: str, name: str) -> FileResponse:
        document = found(hub.result, result_id)
        ref = next((f for f in document["files"] if f["name"] == name), None)
        if ref is None:
            raise HTTPException(404, f"result {result_id} has no file {name}")
        path = _where(ref["where"])
        if path is None or not path.is_file():
            raise HTTPException(404, f"{name} is not held where the hub can read it")
        return FileResponse(path, filename=name)

    def _where(where: dict) -> Path | None:
        if where.get("kind") == "hub":
            return resolve(files_root, where["url"]) if files_root else None
        root = storages.get(where.get("storage"))
        if root is None:
            return None
        path = (root / where["path"]).resolve()
        return path if path.is_relative_to(root.resolve()) else None

    # A worker's upload

    @app.put("/jobs/{job_id}/{attempt}/files/{name}", status_code=201)
    async def upload(
        job_id: str,
        attempt: int,
        name: str,
        request: Request,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict:
        worker = _worker(authorization)
        try:
            await run_in_threadpool(hub.held, job_id, attempt, worker)
        except Exception:
            raise HTTPException(
                403, f"{worker} does not hold job {job_id} attempt {attempt}"
            ) from None
        if files_root is None:
            raise HTTPException(503, "this hub keeps no received files")
        try:
            path = held_path(files_root, job_id, attempt, name)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as part:
            async for chunk in request.stream():
                part.write(chunk)
        shutil.move(part.name, path)
        sha, size = await run_in_threadpool(file_sha256, path)
        return {"name": name, "sha256": sha, "size": size}

    def _worker(authorization: str | None) -> str:
        scheme, _, token = (authorization or "").partition(" ")
        worker = hub.worker_for_token(token) if scheme.lower() == "bearer" and token else None
        if worker is None:
            raise HTTPException(
                401, "a worker's token is needed", headers={"WWW-Authenticate": "Bearer"}
            )
        return worker

    # The pool

    @app.get("/pool/workers")
    def list_workers() -> list[dict]:
        return [worker_dict(w) for w in hub.workers()]

    @app.post("/pool/workers/{name}", status_code=201)
    def add_worker(name: str) -> dict:
        """Add a worker (or give it a new token): the token is shown only here."""
        worker = hub.add_worker(name)
        return worker_dict(worker) | {"token": hub.issue_token(name)}

    # The ledger and the event log

    @app.get("/ledger")
    def get_ledger() -> list[dict]:
        return [e.__dict__ | {"entry_hash": e.entry_hash} for e in hub.ledger()]

    @app.get("/ledger/head")
    def ledger_head() -> dict:
        head = ledger_rules.head(hub.ledger())
        return {"seq": head[0], "entry_hash": head[1]} if head else {"seq": 0, "entry_hash": None}

    @app.get("/events")
    def events(after: int = 0, limit: int = Query(500, le=5000)) -> list[dict]:
        return hub.events_after(after, limit)

    @app.get("/events/stream", response_class=EventSourceResponse)
    async def stream(
        after: int | None = None,
        job_id: str | None = None,
        dataset_id: str | None = None,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> AsyncIterator[ServerSentEvent]:
        seq = int(last_event_id) if last_event_id and last_event_id.isdigit() else (after or 0)
        quiet = 0.0
        while True:
            batch = await run_in_threadpool(hub.events_after, seq, 500)
            for event in batch:
                seq = event["seq"]
                if job_id and event.get("job_id") != job_id:
                    continue
                if dataset_id and event.get("dataset_id") != dataset_id:
                    continue
                yield ServerSentEvent(data=event, event=event["kind"], id=str(seq))
            if batch:
                quiet = 0.0
                continue
            await asyncio.sleep(0.25)
            quiet += 0.25
            if quiet >= PING_S:
                quiet = 0.0
                yield ServerSentEvent(comment="ping")

    return app
