"""The hub's HTTP interface: JSON, described by OpenAPI at `/openapi.json` (rebuild note, 5.3).

For people, the page and the command line: datasets, jobs, results and their
files, the ledger, and the event log, read in pages (`GET /events?after=`) or
followed live with Server-Sent Events (`GET /events/stream`), resuming from
`Last-Event-ID`; and project files, such as a reference model. For workers:
fetching a job's input files and uploading its result's files, with the
worker's own token, good only for the job it holds (ADR 0014).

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
from rapd3.bus.redis_bus import WorkerUserNotPrepared
from rapd3.contract import ledger as ledger_rules
from rapd3.contract.result import file_sha256
from rapd3.hub.files import NAME, PROJECTS, held_path, project_path, resolve
from rapd3.hub.hub import BadSettings, Conflict, Hub, JobStateError, NotFound
from rapd3.hub.models import Dataset, Job, ProjectFile, Worker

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
    inputs: list[dict] = Field(
        default_factory=list,
        description='files besides images: {"as", "kind": "result", "job_id", "role"} '
        'or {"as", "kind": "project_file", "project_id", "name"}',
    )


class Join(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=20, max_length=200)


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
    "inputs",
)


def job_dict(j: Job) -> dict:
    return {"job_id": j.id} | {k: getattr(j, k) for k in JOB_FIELDS}


def project_file_dict(f: ProjectFile) -> dict:
    return {
        "project_id": f.project_id,
        "name": f.name,
        "kind": f.kind,
        "sha256": f.sha256,
        "size": f.size,
        "added": f.added,
        "goes_with": f.goes_with,
    }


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
    hub: Hub,
    *,
    storages: dict[str, Path] | None = None,
    files_root: Path | None = None,
    worker_bus=None,
    prepare_worker=None,
    forget_worker=None,
) -> FastAPI:
    """The app. `worker_bus(name)` says what a worker is told of the message layer
    when it joins: on Redis, its own user and password; `prepare_worker(name)` gives,
    as a join token is made, what an administrator must do first (on Redis, the
    commands that make its user); `forget_worker(name)`, as it is removed, what
    undoes that."""
    storages = {k: Path(v) for k, v in (storages or {}).items()}
    projects_root = storages.get(PROJECTS)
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
        except (JobStateError, Conflict, BadSettings) as error:
            raise HTTPException(
                422 if isinstance(error, BadSettings) else 409, str(error)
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
    def list_jobs(
        state: str | None = None,
        waits_for: str | None = None,
        dataset_id: str | None = None,
        limit: int = Query(100, le=1000),
    ) -> list[dict]:
        found = hub.jobs(state=state, limit=limit, waits_for=waits_for, dataset_id=dataset_id)
        return [job_dict(j) for j in found]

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

    # Project files

    @app.put("/projects/{project_id}/files/{name}")
    async def add_project_file(
        project_id: str,
        name: str,
        request: Request,
        kind: str = "other",
        goes_with: str | None = None,
    ) -> dict:
        """Keep a project file. The same file again changes nothing; a different file
        under a name already used is refused (409)."""
        if projects_root is None:
            raise HTTPException(503, "this hub keeps no project files")
        try:
            path = project_path(projects_root, project_id, name)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as part:
            async for chunk in request.stream():
                part.write(chunk)
        try:
            sha, size = await run_in_threadpool(file_sha256, Path(part.name))
            record, new = await run_in_threadpool(
                found,
                hub.add_project_file,
                project_id,
                name,
                kind=kind,
                sha256=sha,
                size=size,
                goes_with=goes_with,
            )
            if new or not path.exists():
                shutil.move(part.name, path)
        finally:
            Path(part.name).unlink(missing_ok=True)
        return project_file_dict(record) | {"new": new}

    @app.get("/projects/{project_id}/files")
    def list_project_files(project_id: str) -> list[dict]:
        return [project_file_dict(f) for f in hub.project_files(project_id)]

    @app.get("/projects/{project_id}/files/{name}")
    def get_project_file(project_id: str, name: str) -> FileResponse:
        found(hub.project_file, project_id, name)
        path = _project_path(project_id, name)
        if path is None or not path.is_file():
            raise HTTPException(404, f"{name} is not held where the hub can read it")
        return FileResponse(path, filename=name)

    def _project_path(project_id: str, name: str) -> Path | None:
        if projects_root is None:
            return None
        try:
            return project_path(projects_root, project_id, name)
        except ValueError:
            return None

    # A worker's inputs and upload

    @app.get("/jobs/{job_id}/inputs/{name}")
    def get_input(
        job_id: str, name: str, authorization: Annotated[str | None, Header()] = None
    ) -> FileResponse:
        """One of a job's input files, by the name its pipeline needs it as."""
        worker = _worker(authorization)
        job = found(hub.job, job_id)
        if job.worker != worker or job.state != "running":
            raise HTTPException(403, f"{worker} does not hold job {job_id}")
        item = next((i for i in found(hub.resolved_inputs, job) if i["as"] == name), None)
        if item is None:
            raise HTTPException(404, f"job {job_id} has no input {name!r}")
        if item["kind"] == "result":
            path = _where(item["where"])
        else:
            path = _project_path(item["project_id"], item["name"])
        if path is None or not path.is_file():
            raise HTTPException(404, f"{item['name']} is not held where the hub can read it")
        return FileResponse(path, filename=item["name"])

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
        """Add a worker (or give it a new token, and a new Redis password): both are
        shown only here."""
        return _credentials(hub.add_worker(name))

    def _credentials(worker: Worker) -> dict:
        try:
            told = worker_bus(worker.name) if worker_bus else {"kind": "local"}
        except WorkerUserNotPrepared as error:
            raise HTTPException(409, str(error)) from None
        return worker_dict(worker) | {"token": hub.issue_token(worker.name), "bus": told}

    @app.post("/pool/workers/{name}/join", status_code=201)
    def join_token(name: str) -> dict:
        """A one-time token by which the worker joins from its own machine, good for
        24 hours; shown only here."""
        if not NAME.match(name):
            raise HTTPException(422, f"not a worker name rapd3 accepts: {name!r}")
        token, expires = hub.issue_join(name)
        first = prepare_worker(name) if prepare_worker else {}
        return {"name": name, "token": token, "expires": expires} | first

    @app.delete("/pool/workers/{name}")
    def remove_worker(name: str) -> dict:
        """The worker is removed: its tokens stop working, and its Redis user is deleted."""
        worker = found(hub.remove_worker, name)
        undo = (forget_worker(name) or {}) if forget_worker else {}
        return worker_dict(worker) | undo

    @app.post("/join")
    def join(given: Join) -> dict:
        """A worker on another machine joins with its one-time token, and is given its
        HTTP token and how to reach the message layer: shown only here."""
        try:
            name = hub.redeem_join(given.token)
        except NotFound as error:
            raise HTTPException(403, str(error)) from None
        return _credentials(hub.worker(name))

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


# What workers on other machines reach (decision 36, as amended 2026-12-14)

WORKER_PATHS = frozenset(
    {
        "/health",
        "/join",
        "/jobs/{job_id}/inputs/{name}",
        "/jobs/{job_id}/{attempt}/files/{name}",
    }
)


def make_worker_app(hub: Hub, **options) -> FastAPI:
    """The hub's app with only what a worker on another machine needs: joining with
    a one-time token, and fetching and uploading the files of the job it holds, with
    its own token. No record, list, result or event is served, nor the API's
    description. Served over HTTPS on its own address; everything else stays on
    localhost until sign-in (decision 36)."""
    app = make_app(hub, **options)
    app.router.routes = [r for r in app.router.routes if getattr(r, "path", None) in WORKER_PATHS]
    app.openapi_url = app.docs_url = app.redoc_url = None
    return app
