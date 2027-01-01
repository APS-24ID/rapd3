"""The hub's HTTP interface: JSON under `/api/v1/`, described by OpenAPI at
`/api/v1/openapi.json` (rebuild note, 5.3), so the website's own pages can have
the addresses outside it (web design, section 9).

For people, the page and the command line: datasets, jobs, results and their
files, the ledger, and the event log, read in pages (`GET /events?after=`) or
followed live with Server-Sent Events (`GET /events/stream`), resuming from
`Last-Event-ID`; and project files, such as a reference model. For workers:
fetching a job's input files and uploading its result's files, with the
worker's own token, good only for the job it holds (ADR 0014).

Sign-in (`sign_in.py`) is switched on by `rapd3 start --sign-in FILE`. Without
it the hub listens on localhost only (decision 36): anyone who can reach it is
someone on this machine. With it, every address under `/api/v1/` except those in
`OPEN_PATHS` needs a session, made by signing in through the OpenID Connect
provider, or this machine's own key (`hub.key` in the data folder), which the
command line sends; a worker's addresses keep their own tokens, and a share link's
(`share_api.py`) theirs.
"""

import asyncio
import hmac
import html
import shutil
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.routing import compile_path

from rapd3 import __version__
from rapd3.bus.redis_bus import WorkerUserNotPrepared
from rapd3.contract import ledger as ledger_rules
from rapd3.contract.files import FileRef
from rapd3.contract.result import file_sha256
from rapd3.hub.access import Access, Forbidden, Viewer
from rapd3.hub.connector_api import add_connectors
from rapd3.hub.entry_api import add_entry
from rapd3.hub.errors import BadSettings, Conflict, JobStateError, NotFound
from rapd3.hub.files import NAME, PROJECTS, held_path, project_path, resolve
from rapd3.hub.hub import Hub
from rapd3.hub.infrastructure import Infrastructure
from rapd3.hub.models import Dataset, Job, ProjectFile, Worker
from rapd3.hub.people_api import _by, add_records
from rapd3.hub.people_api import only as limited_to
from rapd3.hub.pictures_api import add_pictures
from rapd3.hub.share_api import HEADERS as SHARED_HEADERS
from rapd3.hub.share_api import LARGEST_OPENING, SHARED_PATHS, add_shares
from rapd3.hub.sign_in import NotAllowed, ProviderUnreachable, SignIn, SignInRefused
from rapd3.hub.structures import verdict
from rapd3.outlet.health import reading as outlet_health

PING_S = 15.0
LOCAL = "local"  # whoever holds this machine's key: no person
API = "/api/v1"
# Every read a page starts from carries the event log's head as it was just before
# the read (web design, section 6): following the stream from it misses nothing.
SEQ_HEADER = "Rapd3-Event-Seq"
# The website, built in CI and put in the wheel (web design, section 9)
SITE = Path(__file__).resolve().parents[1] / "web" / "static"
NO_SITE = """<!doctype html><meta charset="utf-8"><title>rapd3</title>
<p>This installation of rapd3 has no website: it was built without it.
The hub's API is at <a href="/api/v1/docs">/api/v1/docs</a>.</p>
"""


UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _page(title: str, text: str, status: int) -> HTMLResponse:
    """A short page for the way back from the provider, which a browser shows."""
    return HTMLResponse(
        f'<!doctype html><meta charset="utf-8"><title>rapd3: {html.escape(title)}</title>'
        f"<h1>{html.escape(title)}</h1><p>{html.escape(text)}</p>"
        '<p><a href="/api/v1/sign-in">Sign in again</a> or <a href="/">go to rapd3</a>.</p>',
        status_code=status,
    )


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
    time_limit_s: float | None = Field(None, gt=0, description="default: the pipeline's own")
    requester: dict = Field(default_factory=lambda: {"kind": "person", "id": "local"})
    inputs: list[dict] = Field(
        default_factory=list,
        description='files besides images: {"as", "kind": "result", "job_id", "role"} '
        'or {"as", "kind": "project_file", "project_id", "name"}',
    )
    supersedes: str | None = Field(None, description="the wrong result this job corrects")


class Join(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=20, max_length=200)


class Cancel(BaseModel):
    reason: str = "cancelled"
    by: str = "local"


# What the website reads, described in full so that its client, generated from
# `/api/v1/openapi.json`, is typed (web design, section 9). Every field is always
# sent, so each is required in the description, even one that may be null.


class Out(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class LocationOut(Out):
    storage: str
    key: str
    original: bool = True
    added: str | None = None


class WedgeOut(Out):
    start: float = Field(description="degrees")
    width: float = Field(description="degrees an image")
    images: int


class DatasetOut(Out):
    dataset_id: str
    created: str
    source: str | None = None
    source_dataset_id: str | None = None
    kind: str
    state: str = Field(description="anticipated, collecting, complete, aborted or withdrawn")
    first: int | None = None
    last: int | None = None
    locations: list[LocationOut]
    series_unique_id: str | None = Field(
        None, description="the detector's unique id for the series"
    )
    beamline: str | None = Field(None, description="none if its sender named none")
    run_number: int | str | None = None
    sample_id: str | None = Field(None, description="the sample, as the sender named it")
    wedges: list[WedgeOut] | None = Field(
        None, description="each wedge's rotation as collected, in the file's order (ADR 0018)"
    )


class DatasetPage(Out):
    datasets: list[DatasetOut] = Field(description="newest first")
    next: str | None = Field(description="the `before` of the next page; none on the last")


class ProjectFileOut(Out):
    """A file of a project, such as a model: kept by the hub, never changed."""

    project_id: str
    name: str
    kind: str = Field(description="model, sequence, free_set or other")
    sha256: str
    size: int
    added: str
    goes_with: str | None = Field(description="the project file it is kept for")


class ResultFigures(Out):
    """A result's key figures, as a list or a row shows them."""

    result_id: str
    attempt: int
    question: str
    outcome: str = Field(description="succeeded or negative")
    created: str
    record_hash: str
    space_group_number: int | None = None
    space_group: str | None = Field(None, description="Hermann–Mauguin symbol")
    d_high: float | None = Field(None, description="Å")
    percent_possible: float | None = None
    negative_reason: str | None = None
    negative_message: str | None = None
    lattice: str | None = Field(None, description="a characterisation's Bravais lattice, e.g. tP")
    r_free: float | None = Field(None, description="of a model fitted, after refinement")
    supersedes: str | None = Field(None, description="the wrong result this one corrects")
    superseded_by: str | None = Field(None, description="the result that corrects this one")


class JobOut(Out):
    job_id: str
    supersedes: str | None = Field(None, description="the wrong result it is run to correct")
    dataset_id: str | None = None
    question: str
    pipeline: str
    settings: dict
    requester: dict
    priority: int
    standard: bool
    state: str = Field(description="queued, running, succeeded, negative, failed, cancelled, lost")
    attempt: int
    worker: str | None = None
    waits_for: str | None = None
    time_limit_s: float
    cancel_requested: str | None = None
    queued_at: str
    started_at: str | None = None
    ended_at: str | None = None
    step: str | None = Field(None, description="the last step reported")
    reason: str | None = None
    partial: dict | None = Field(None, description="the summary so far, while it runs")
    waiting: dict | None = Field(
        None, description='why no worker has taken it: {"why", "message", "workers"}'
    )
    result_id: str | None = None
    inputs: list[dict] | None = None


class ProcessingJob(JobOut):
    result: ResultFigures | None = None
    used_by: list[str] = Field(description="the jobs that took this job's result as an input")


class KnownStructureOut(Out):
    """A structure already solved that the crystal seems to be (ADR 0030)."""

    confirmed: bool = Field(description="whether its model, placed and refined, fits the data")
    source: str = Field(description="pdb: a PDB entry; own: the group's own earlier model")
    entry: str | None = Field(None, description="the PDB entry, also the one an own model began as")
    protein: str | None = None
    r_free: float | None = Field(None, description="the best fit's")
    result_id: str = Field(description="the result that found it")


class Processing(Out):
    dataset: DatasetOut
    jobs: list[ProcessingJob] = Field(description="oldest first")
    known_structure: KnownStructureOut | None = None


class ProcessingPage(Out):
    datasets: list[Processing] = Field(description="newest first")
    next: str | None = Field(description="the `before` of the next page; none on the last")


class JobPlace(Out):
    """A job in a list, with the dataset to call it by."""

    job: JobOut
    dataset: DatasetOut | None


class QueueOut(Out):
    at: str
    waiting: list[JobPlace] = Field(
        description="in the order they are given out, those that wait for another job last"
    )
    n_waiting: int = Field(description="how many wait, if more than are listed")
    running: list[JobPlace] = Field(description="the longest running first")
    ended: list[JobPlace] = Field(
        description="failed, lost or cancelled in the last 24 h, newest first"
    )


class Coming(Out):
    """A dataset its sender says is about to be collected."""

    received: str
    kind: str | None
    key: str | None = Field(description="the file it is to be written to, if known")
    images: int | None


class BeamlineOut(Out):
    beamline: str | None = Field(description="none: datasets whose sender named none")
    coming: list[Coming]
    datasets: list[Processing] = Field(description="the newest few, newest first")


class Refused(Out):
    seq: int
    at: str
    sender: str | None
    reason: str


class Attention(Out):
    jobs: list[JobPlace] = Field(
        description="no worker can take it; or failed or lost in the last 24 h, and not "
        "run again by the same pipeline since"
    )
    refused: list[Refused] = Field(description="signals refused in the last 24 h")


class WorkerCounts(Out):
    idle: int
    busy: int
    offline: int


class StatusOut(Out):
    """Every beamline now, and what needs attention (web design, 5.1)."""

    at: str
    beamlines: list[BeamlineOut] = Field(description="by name, the unnamed last")
    workers: WorkerCounts
    waiting: int = Field(description="jobs that wait")
    oldest_waiting: str | None = Field(description="when the longest waiting was queued")
    attention: Attention


class LedgerPlace(Out):
    seq: int = Field(description="the result's place in the ledger")
    entry_hash: str
    time: str


class ProgramUsed(Out):
    name: str
    version: str | None


class ResultSummary(Out):
    """A result without its display blocks, files and provenance."""

    result_id: str
    question: str
    outcome: str
    summary_version: str
    summary: dict[str, Any]
    programs: list[ProgramUsed]


class ResultContext(Out):
    """What a result's page shows beside the document (web design, 5.5): the result's
    key figures, the job that made it, its dataset, and its place in the ledger."""

    result: ResultFigures
    job: JobOut | None = Field(description="none only if the job's record is gone")
    dataset: DatasetOut | None = Field(description="none for a result made without one")
    ledger: LedgerPlace | None = Field(description="none until the hub has entered it")


class ResultDocument(BaseModel):
    """A result as it was made and is kept, never rewritten (rapd3-result-summary.md).
    The summary's shape is named by `summary_version`; each block's by its `type`.
    Its `record_hash` is taken over these very bytes, less `record_hash` and
    `annotations`, so the hub sends the stored document as it is."""

    result_id: str
    job_id: str
    question: str
    summary_version: str = Field(description='e.g. "reduce/1"')
    summary: dict[str, Any]
    blocks: list[dict[str, Any]] = Field(description="display blocks, in the pipeline's order")
    files: list[FileRef]
    provenance: dict[str, Any]
    supersedes: str | None
    record_hash: str
    annotations: list[dict[str, Any]] = []


class EventOut(Out):
    """One event of the log. Its other fields depend on its kind."""

    model_config = ConfigDict(extra="allow", json_schema_serialization_defaults_required=True)
    seq: int
    at: str
    kind: str
    dataset_id: str | None = None
    job_id: str | None = None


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
        "series_unique_id": (d.meta or {}).get("series_unique_id"),
        "beamline": (d.meta or {}).get("beamline"),
        "run_number": (d.meta or {}).get("run_number"),
        "sample_id": (d.meta or {}).get("sample_id"),
        "wedges": (d.meta or {}).get("wedges"),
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
    "waiting",
    "supersedes",
)


def job_dict(j: Job) -> dict:
    return {"job_id": j.id} | {k: getattr(j, k) for k in JOB_FIELDS}


def result_figures(r, superseded_by: str | None = None) -> dict | None:
    """A result's key figures, as a list or a row shows them; the whole document is
    at `/results/{result_id}`."""
    if r is None:
        return None
    summary = r.document.get("summary") or {}
    symmetry = summary.get("cell_symmetry") or {}
    return {
        "result_id": r.id,
        "attempt": r.attempt,
        "question": r.question,
        "outcome": r.outcome,
        "created": r.created,
        "record_hash": r.record_hash,
        "space_group_number": r.space_group_number,
        "space_group": (symmetry.get("space_group") or {}).get("symbol"),
        "d_high": r.d_high,
        "percent_possible": r.percent_possible,
        "negative_reason": r.negative_reason,
        "negative_message": (summary.get("negative") or {}).get("message"),
        "lattice": ((summary.get("lattice") or {}).get("lattice") or {}).get("lattice"),
        "r_free": ((summary.get("refinement") or {}).get("r_free") or {}).get("after"),
        "supersedes": r.document.get("supersedes"),
        "superseded_by": superseded_by,
    }


def processing_dict(got: dict) -> dict:
    """A dataset and its jobs, as `Hub.dataset_processing` gives them."""
    used_by: dict[str, list[str]] = {}
    for job in got["jobs"]:
        for item in job.inputs or []:
            if item.get("kind") == "result" and item.get("job_id"):
                used_by.setdefault(item["job_id"], []).append(job.id)
    return {
        "dataset": dataset_dict(got["dataset"]),
        "jobs": [
            job_dict(j)
            | {
                "result": result_figures(
                    got["results"].get(j.result_id), got["superseded"].get(j.result_id)
                ),
                "used_by": used_by.get(j.id, []),
            }
            for j in got["jobs"]
        ],
        "known_structure": verdict(got["jobs"], got["results"]),
    }


def job_place(got: dict) -> dict:
    dataset = got["dataset"]
    return {"job": job_dict(got["job"]), "dataset": dataset_dict(dataset) if dataset else None}


def status_dict(got: dict) -> dict:
    return got | {
        "beamlines": [
            {
                "beamline": b["beamline"],
                "coming": [
                    {
                        "received": a.received,
                        "kind": a.kind,
                        "key": a.key,
                        "images": a.body.get("expected_frames"),
                    }
                    for a in b["coming"]
                ],
                "datasets": [processing_dict(p) for p in b["datasets"]],
            }
            for b in got["beamlines"]
        ],
        "attention": {
            "jobs": [job_place(j) for j in got["attention"]["jobs"]],
            "refused": [
                {
                    "seq": e.seq,
                    "at": e.at,
                    "sender": e.body.get("sender"),
                    "reason": e.body.get("reason") or "",
                }
                for e in got["attention"]["refused"]
            ],
        },
    }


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


class DiskSpace(Out):
    free: int = Field(description="bytes")
    total: int = Field(description="bytes")


class Machine(Out):
    name: str | None = Field(description="its host name; none if only its address is known")
    address: str | None = Field(description="its address on the network, if known")
    system: str | None = Field(description="its operating system, if known")
    known_as: list[str] = Field(description="what the rest of the answer calls it")


class HubPlace(Out):
    host: str
    address: str | None
    pid: int
    started: str
    version: str
    site: str
    system: str
    folder: str | None = Field(description="where it keeps results and logs")
    disk: DiskSpace | None = Field(description="of the disk that folder is on")
    rules: list[str] = Field(description="the planner's rules")
    workers_at: str | None = Field(description="where workers on other machines reach it")


class DatabaseMember(Out):
    address: str
    role: str = Field(description="primary, secondary or not reached")


class DatabasePlace(Out):
    name: str
    state: str = Field(description="up, warning or down")
    message: str | None
    set: str | None = Field(description="the replica set's name")
    version: str | None
    size: int | None = Field(description="bytes of data in rapd3's database")
    members: list[DatabaseMember]


class MessagesPlace(Out):
    kind: str
    state: str = Field(description="up or down")
    message: str | None
    address: str | None
    hosts: list[str]
    version: str | None


class ServiceUses(Out):
    part: str = Field(description="what it relies on, e.g. Redis")
    hosts: list[str]


class ServicePlace(Out):
    name: str = Field(description="sender or outlet")
    state: str = Field(description="up, warning, silent, or unknown if never heard from")
    message: str | None
    host: str | None
    address: str | None
    system: str | None = Field(description="its machine's operating system")
    pid: int | None
    started: str | None
    version: str | None
    age_s: float | None = Field(description="since its last heartbeat")
    details: dict[str, str] = Field(description="what it does, in its own words")
    uses: list[ServiceUses] = Field(description="servers it relies on that the hub may not")


class WorkerJob(Out):
    job_id: str
    pipeline: str
    dataset_id: str | None
    step: str | None = Field(description="the last step it finished")
    started_at: str | None


class WorkerPlace(Out):
    name: str
    state: str = Field(description="idle, busy or offline")
    host: str | None
    address: str | None
    system: str | None = Field(description="its machine's operating system")
    ready_at: str | None
    idle_since: str | None
    job: WorkerJob | None
    takes: list[str]
    cannot: dict[str, str] = Field(
        description="the pipelines it cannot run, and why; not those it was not told to take"
    )
    rank: int | None
    cores: int | None
    gpu: bool
    programs: dict[str, str | None] = Field(description="each program's version")
    storage: dict[str, str] = Field(description="the storage it reads, and where")


class QueueCounts(Out):
    queued: int
    running: int
    succeeded: int = Field(description="ended in the last 24 h, as are the rest")
    negative: int
    failed: int
    lost: int
    cancelled: int


class InfrastructureOut(Out):
    """What of rapd3 runs where, as the hub knows it."""

    at: str
    hub: HubPlace
    database: DatabasePlace
    messages: MessagesPlace
    services: list[ServicePlace]
    workers: list[WorkerPlace]
    queue: QueueCounts
    machines: list[Machine] = Field(description="every machine the rest names, the hub's first")


class PersonsGroup(Out):
    group_id: str
    group_name: str
    admin: bool = Field(description="whether they look after its members")


class Person(Out):
    sub: str
    name: str
    email: str | None = None
    staff: bool = Field(True, description="whether they see everything, or only their groups'")
    groups: list[PersonsGroup] = []


class Me(Out):
    sign_in: bool = Field(description="whether this hub has sign-in switched on")
    person: Person | None = Field(
        description="who is signed in, or whose view this is; none if no one"
    )
    view_as: bool = Field(
        False, description="this address shows rapd3 as `person` sees it, for development"
    )
    sharing: bool = Field(
        False, description="whether `person` can make links to results (`share_api.py`)"
    )


def make_app(
    hub: Hub,
    *,
    storages: dict[str, Path] | None = None,
    files_root: Path | None = None,
    worker_bus=None,
    prepare_worker=None,
    forget_worker=None,
    only: frozenset[str] | None = None,
    site: Path | None = SITE,
    sign_in: SignIn | None = None,
    local_key: str | None = None,
    outlet_beat=None,
    infrastructure: Infrastructure | None = None,
    view_as: str | None = None,
) -> FastAPI:
    """The app. `worker_bus(name)` says what a worker is told of the message layer
    when it joins: on Redis, its own user and password; `prepare_worker(name)` gives,
    as a join token is made, what an administrator must do first (on Redis, the
    commands that make its user); `forget_worker(name)`, as it is removed, what
    undoes that. `only`: serve these paths alone (under `/api/v1`), and no
    description of the API, nor the website. `site`: the website's built files,
    served at every address outside `/api/`. `sign_in`: if given, the API needs a
    session or `local_key` (module docstring). `outlet_beat()`: the outlet's heartbeat
    as set in the message layer, or None (ADR 0016). `infrastructure`: what of rapd3
    runs where; by default, as far as the hub alone can say. `view_as`: a user's id,
    to answer everyone who reaches this app as that user, limited as `access.py` says:
    for development, before sign-in, and never with it."""
    if view_as and sign_in:
        raise ValueError("view_as is for development, without sign-in")
    access = Access(hub)
    places = infrastructure or Infrastructure(hub)
    storages = {k: Path(v) for k, v in (storages or {}).items()}
    projects_root = storages.get(PROJECTS)
    app = FastAPI(
        title="rapd3 hub",
        version=__version__,
        description="The record of every dataset, job and result.",
        openapi_url=None if only else f"{API}/openapi.json",
        docs_url=None if only else f"{API}/docs",
        redoc_url=None,
    )
    api = APIRouter(prefix=API)

    @app.middleware("http")
    async def shared_headers(request: Request, call_next):
        """What a share link opens is not indexed, framed, kept or named to other sites."""
        path = request.url.path
        if path.startswith(f"{API}/shared/") and request.method == "POST":
            length = request.headers.get("content-length", "")
            if not length.isdecimal() or int(length) > LARGEST_OPENING:  # open to anyone
                return JSONResponse({"detail": "too large"}, status_code=413)
        response = await call_next(request)
        if path.startswith(("/shared/", f"{API}/shared/")):
            response.headers.update(SHARED_HEADERS)
            if path.startswith(API):
                response.headers["Cache-Control"] = "no-store"
        return response

    @app.middleware("http")
    async def event_seq(request: Request, call_next):
        reads = request.method == "GET" and request.url.path.startswith(API)
        if request.url.path.startswith(f"{API}/shared/"):  # how much goes on is not theirs
            return await call_next(request)
        streamed = any(p in request.url.path for p in ("/files/", "/inputs/", "/pictures/"))
        if not reads or streamed or request.url.path.endswith("/events/stream"):
            return await call_next(request)
        seq = await run_in_threadpool(hub.event_head)
        response = await call_next(request)
        response.headers[SEQ_HEADER] = str(seq)
        return response

    def _who(request: Request) -> tuple[dict | None, bool]:
        """Who is asking, and whether by the session cookie (which a browser sends by
        itself, so it is the one to guard against other sites)."""
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if (
            local_key
            and scheme.lower() == "bearer"
            and hmac.compare_digest(token.encode(), local_key.encode())
        ):
            return {"sub": LOCAL, "name": "this machine", "email": None}, False
        return sign_in.person(request.cookies.get(sign_in.settings.cookie)), True

    def _same_site(request: Request) -> bool:
        origin = request.headers.get("origin")
        if origin is not None:
            own = f"{request.url.scheme}://{request.url.netloc}"
            return origin in (own, sign_in.settings.origin)
        return request.headers.get("sec-fetch-site") in (None, "same-origin", "none")

    @app.middleware("http")
    async def signed_in(request: Request, call_next):
        """With sign-in on, the API answers only a session or this machine's key."""
        path = request.url.path
        if sign_in is None or not (path == API or path.startswith(API + "/")):
            return await call_next(request)
        if any(pattern.match(path) for pattern in _OPEN):
            return await call_next(request)
        person, by_cookie = await run_in_threadpool(_who, request)
        if person is None:
            return JSONResponse(
                {"detail": "sign in first"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="rapd3"'},
            )
        if by_cookie and request.method in UNSAFE and not _same_site(request):
            return JSONResponse({"detail": "a request from another site"}, status_code=403)
        request.state.person = person
        return await call_next(request)

    @app.middleware("http")
    async def viewed(request: Request, call_next):
        """With `view_as`, the API answers as it would that user."""
        path = request.url.path
        ours = path == API or path.startswith(API + "/")
        if view_as is None or not ours or any(p.match(path) for p in _TOKENED):
            return await call_next(request)

        def ask() -> Viewer:
            viewer = access.viewer(view_as)
            access.check(viewer, request.method, path.removeprefix(API))
            return viewer

        try:
            viewer = await run_in_threadpool(ask)
        except Forbidden as error:
            return JSONResponse({"detail": str(error)}, status_code=403)
        except NotFound as error:
            return JSONResponse({"detail": str(error)}, status_code=404)
        request.state.viewer = viewer
        request.state.person = {"sub": viewer.id, "name": viewer.name}
        return await call_next(request)

    def found(call, *args, **kw):
        try:
            return call(*args, **kw)
        except NotFound as error:
            raise HTTPException(404, str(error)) from None
        except Forbidden as error:
            raise HTTPException(403, str(error)) from None
        except (JobStateError, Conflict, BadSettings) as error:
            raise HTTPException(
                422 if isinstance(error, BadSettings) else 409, str(error)
            ) from None
        except LookupError as error:
            raise HTTPException(422, str(error)) from None

    @api.get("/health")
    def health() -> dict:
        """The hub answers; and the outlet, if one has run: its heartbeat, how far
        behind rapd3 it is, and a warning when it is silent or far behind. Processing
        does not wait for the outlet, so `ok` is the hub's alone."""
        outlet = None
        if outlet_beat is not None:
            try:
                outlet = outlet_health(outlet_beat())
            except Exception as error:  # the message layer unreachable
                outlet = {"ok": False, "warning": f"its heartbeat cannot be read: {error}"}
        return {"ok": True, "version": __version__, "outlet": outlet}

    @api.get("/infrastructure", response_model=InfrastructureOut)
    def read_infrastructure() -> dict:
        """What of rapd3 runs where: the hub, its database and message layer, the
        services beside it, its workers and its queue."""
        return places.read()

    # Signing in (sign_in.py)

    @api.get("/me", response_model=Me)
    def me(request: Request) -> dict:
        """Whether sign-in is on, and who is signed in: open to anyone, so a page can
        tell whether to offer signing in."""
        if view_as is not None:
            viewer = request.state.viewer
            person = {"sub": viewer.id, "name": viewer.name, "staff": viewer.staff}
            person["groups"] = access.names(viewer)
            return {"sign_in": False, "person": person, "view_as": True, "sharing": True}
        if sign_in is None:
            return {"sign_in": False, "person": None}
        person, _ = _who(request)
        known = person is not None and person["sub"] != LOCAL
        return {"sign_in": True, "person": person, "sharing": known}

    @api.get("/sign-in", status_code=302, response_class=RedirectResponse)
    def begin_sign_in(next: str | None = None):
        """Off to the provider, to come back to `next`, a path on this site."""
        if sign_in is None:
            raise HTTPException(404, "sign-in is not switched on")
        try:
            return RedirectResponse(sign_in.begin(next), status_code=302)
        except ProviderUnreachable as error:
            return _page("The sign-in service cannot be reached", str(error), 503)

    @api.get("/sign-in/callback", include_in_schema=False)
    def finish_sign_in(
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
    ):
        if sign_in is None:
            raise HTTPException(404, "sign-in is not switched on")
        if error is not None:
            return _page(
                "Not signed in", f"The sign-in service said: {error_description or error}", 400
            )
        if not code or not state:
            return _page("Not signed in", "The sign-in service sent no code.", 400)
        try:
            key, _person, next_path = sign_in.finish(code, state)
        except NotAllowed as refused:
            return _page("Not let in", str(refused), 403)
        except SignInRefused as refused:
            return _page("Not signed in", str(refused), 400)
        except ProviderUnreachable as unreachable:
            return _page("The sign-in service cannot be reached", str(unreachable), 503)
        response = RedirectResponse(next_path, status_code=303)
        response.set_cookie(
            sign_in.settings.cookie,
            key,
            max_age=int(sign_in.settings.session_hours * 3600),
            path="/",
            secure=sign_in.settings.secure,
            httponly=True,
            samesite="lax",
        )
        return response

    @api.post("/sign-out", status_code=204)
    def sign_out(request: Request):
        """The session ends here; the provider's own session is left as it is."""
        if sign_in is None:
            raise HTTPException(404, "sign-in is not switched on")
        sign_in.end(request.cookies.get(sign_in.settings.cookie))
        response = Response(status_code=204)
        response.delete_cookie(
            sign_in.settings.cookie,
            path="/",
            secure=sign_in.settings.secure,
            httponly=True,
            samesite="lax",
        )
        return response

    # Datasets and jobs

    @api.post("/datasets", status_code=201)
    def add_dataset(new: NewDataset) -> dict:
        dataset, created = hub.add_dataset(**new.model_dump())
        return dataset_dict(dataset) | {"new": created}

    @api.get("/datasets", response_model=DatasetPage)
    def list_datasets(
        state: str | None = None,
        beamline: str | None = None,
        session_id: str | None = None,
        sample_id: str | None = None,
        project_id: str | None = None,
        kind: str | None = None,
        since: str | None = None,
        before: str | None = None,
        limit: int = Query(50, ge=1, le=500),
        *,
        request: Request,
    ) -> dict:
        """Datasets, newest first. `next`, when there may be more, is the `before`
        that gives the next page. `sample_id` and `kind` find a sample's snapshots or
        runs, as a run's page links to the snapshots of its sample (ADR 0018);
        `project_id` finds the datasets of a project's samples."""
        page = found(
            hub.find_datasets,
            state=state,
            beamline=beamline,
            session_id=session_id,
            sample_id=sample_id,
            project_id=project_id,
            kind=kind,
            since=since,
            before=before,
            limit=limit,
            groups=limited_to(request),
        )
        return {
            "datasets": [dataset_dict(d) for d in page],
            "next": page[-1].id if len(page) == limit else None,
        }

    @api.get("/datasets/{dataset_id}", response_model=DatasetOut)
    def get_dataset(dataset_id: str) -> dict:
        return dataset_dict(found(hub.dataset, dataset_id))

    @api.get("/datasets/{dataset_id}/processing", response_model=Processing)
    def dataset_processing(dataset_id: str) -> dict:
        """The dataset and every job on it, oldest first: each with its settings, its
        state, its result's key figures, and the jobs that took its result as an
        input (`used_by`), such as the DIMPLE run on a reduction."""
        return processing_dict(found(hub.dataset_processing, dataset_id))

    @api.get("/processing", response_model=ProcessingPage)
    def list_processing(
        state: str | None = None,
        beamline: str | None = None,
        session_id: str | None = None,
        sample_id: str | None = None,
        project_id: str | None = None,
        kind: str | None = None,
        since: str | None = None,
        before: str | None = None,
        limit: int = Query(50, ge=1, le=200),
        *,
        request: Request,
    ) -> dict:
        """`GET /datasets`, each dataset with its processing: a list's rows in one read."""
        page = found(
            hub.datasets_processing,
            state=state,
            beamline=beamline,
            session_id=session_id,
            sample_id=sample_id,
            project_id=project_id,
            kind=kind,
            since=since,
            before=before,
            limit=limit,
            groups=limited_to(request),
        )
        return {
            "datasets": [processing_dict(p) for p in page],
            "next": page[-1]["dataset"].id if len(page) == limit else None,
        }

    @api.get("/status", response_model=StatusOut)
    def read_status() -> dict:
        """Every beamline now: what it is about to collect, its newest datasets with
        their processing, the workers and queue, and what needs attention."""
        return status_dict(hub.status())

    @api.get("/queue", response_model=QueueOut)
    def read_queue() -> dict:
        """The jobs that wait, in the order they are given out, those that run, and
        the last day's that gave no result."""
        got = hub.queue()
        lists = {k: [job_place(j) for j in got[k]] for k in ("waiting", "running", "ended")}
        return got | lists

    @api.post("/jobs", status_code=201)
    def queue_job(new: NewJob) -> dict:
        return job_dict(found(hub.queue_job, **new.model_dump()))

    @api.get("/jobs", response_model=list[JobOut])
    def list_jobs(
        state: str | None = None,
        waits_for: str | None = None,
        dataset_id: str | None = None,
        limit: int = Query(100, le=1000),
    ) -> list[dict]:
        found = hub.jobs(state=state, limit=limit, waits_for=waits_for, dataset_id=dataset_id)
        return [job_dict(j) for j in found]

    @api.get("/jobs/{job_id}", response_model=JobOut)
    def get_job(job_id: str) -> dict:
        return job_dict(found(hub.job, job_id))

    @api.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, cancel: Cancel | None = None) -> dict:
        cancel = cancel or Cancel()
        return job_dict(found(hub.cancel_job, job_id, cancel.reason, by=cancel.by))

    # Results and their files

    # documented, not passed through a model: the hub sends the stored bytes' content
    @api.get(
        "/results/{result_id}", response_model=None, responses={200: {"model": ResultDocument}}
    )
    def get_result(result_id: str) -> dict:
        return found(hub.result, result_id)

    @api.get("/results/{result_id}/context", response_model=ResultContext)
    def result_context(result_id: str) -> dict:
        got = found(hub.result_context, result_id)
        entry = got["ledger"]
        return {
            "result": result_figures(got["result"], got["superseded_by"]),
            "job": job_dict(got["job"]) if got["job"] else None,
            "dataset": dataset_dict(got["dataset"]) if got["dataset"] else None,
            "ledger": (
                {"seq": entry.seq, "entry_hash": entry.entry_hash, "time": entry.time}
                if entry
                else None
            ),
        }

    @api.get("/results/{result_id}/summary", response_model=ResultSummary)
    def result_summary(result_id: str) -> dict:
        """What a card shows of a result: its summary and programs, without the display
        blocks, which can be many times larger."""
        document = found(hub.result, result_id)
        execution = (document.get("provenance") or {}).get("execution") or {}
        programs = {
            (p.get("name"), p.get("version")): None for p in execution.get("programs") or []
        }
        return {
            "result_id": result_id,
            "question": document["question"],
            "outcome": "negative" if document["summary"].get("negative") else "succeeded",
            "summary_version": document["summary_version"],
            "summary": document["summary"],
            "programs": [{"name": n, "version": v} for n, v in programs],
        }

    @api.get("/results/{result_id}/files/{name}")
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

    # Links to a result, for someone with no account

    def _may_see(user_id: str, result_id: str) -> bool:
        """Whether someone may see a result now: whoever is let in may see them all,
        until signing in uses the rules of `access.py`."""
        if sign_in is not None:
            return user_id in sign_in.settings.allow
        try:
            access.check(access.viewer(user_id), "GET", f"/results/{result_id}")
        except (Forbidden, NotFound):
            return False
        return True

    add_shares(
        api,
        hub,
        found,
        who=_by,
        may_see=_may_see if sign_in or view_as else None,
        where=_where,
        public_url=sign_in.settings.public_url if sign_in else None,
    )

    # Groups, sessions, projects and samples

    add_records(api, hub, found, access)
    add_connectors(api, hub, found)
    add_entry(api, hub, found, _by)
    add_pictures(api, hub, found)

    # Project files

    @api.put("/projects/{project_id}/files/{name}")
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

    @api.get("/projects/{project_id}/files", response_model=list[ProjectFileOut])
    def list_project_files(project_id: str) -> list[dict]:
        return [project_file_dict(f) for f in hub.project_files(project_id)]

    @api.get("/projects/{project_id}/files/{name}")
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

    @api.get("/jobs/{job_id}/inputs/{name}")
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

    @api.put("/jobs/{job_id}/{attempt}/files/{name}", status_code=201)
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

    @api.get("/pool/workers")
    def list_workers() -> list[dict]:
        return [worker_dict(w) for w in hub.workers()]

    @api.post("/pool/workers/{name}", status_code=201)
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

    @api.post("/pool/workers/{name}/join", status_code=201)
    def join_token(name: str) -> dict:
        """A one-time token by which the worker joins from its own machine, good for
        24 hours; shown only here."""
        if not NAME.match(name):
            raise HTTPException(422, f"not a worker name rapd3 accepts: {name!r}")
        token, expires = hub.issue_join(name)
        first = prepare_worker(name) if prepare_worker else {}
        return {"name": name, "token": token, "expires": expires} | first

    @api.delete("/pool/workers/{name}")
    def remove_worker(name: str) -> dict:
        """The worker is removed: its tokens stop working, and its Redis user is deleted."""
        worker = found(hub.remove_worker, name)
        undo = (forget_worker(name) or {}) if forget_worker else {}
        return worker_dict(worker) | undo

    @api.post("/join")
    def join(given: Join) -> dict:
        """A worker on another machine joins with its one-time token, and is given its
        HTTP token and how to reach the message layer: shown only here."""
        try:
            name = hub.redeem_join(given.token)
        except NotFound as error:
            raise HTTPException(403, str(error)) from None
        return _credentials(hub.worker(name))

    # The ledger and the event log

    @api.get("/ledger")
    def get_ledger() -> list[dict]:
        return [e.__dict__ | {"entry_hash": e.entry_hash} for e in hub.ledger()]

    @api.get("/ledger/head")
    def ledger_head() -> dict:
        head = ledger_rules.head(hub.ledger())
        return {"seq": head[0], "entry_hash": head[1]} if head else {"seq": 0, "entry_hash": None}

    @api.get("/events", response_model=list[EventOut])
    def events(
        after: int = 0,
        limit: int = Query(500, le=5000),
        dataset_id: str | None = None,
        job_id: str | None = None,
        *,
        request: Request,
    ) -> list[dict]:
        """Events after `after`, oldest first; only a dataset's or a job's, if asked.
        A page reads a dataset's past events beside its state, then follows the
        stream from the seq that read gave (web design, section 6)."""
        viewer = getattr(request.state, "viewer", None)
        if viewer and not viewer.staff:
            # All of one thing's or none, so that a page is short only at the log's end
            one = f"/datasets/{dataset_id}" if dataset_id else f"/jobs/{job_id}"
            if not (dataset_id or job_id):
                raise HTTPException(403, "ask for a dataset's events, or a job's")
            try:
                access.check(viewer, "GET", one)
            except Forbidden as error:
                raise HTTPException(403, str(error)) from None
            except NotFound as error:
                raise HTTPException(404, str(error)) from None
        return hub.events_after(after, limit, dataset_id=dataset_id, job_id=job_id)

    @api.get("/events/stream", response_class=EventSourceResponse)
    async def stream(
        after: int | None = None,
        job_id: str | None = None,
        dataset_id: str | None = None,
        kind: Annotated[list[str] | None, Query()] = None,
        last_event_id: Annotated[str | None, Header()] = None,
        *,
        request: Request,
    ) -> AsyncIterator[ServerSentEvent]:
        """The event log, live. `kind` (repeatable) keeps only those kinds, or a
        family with a trailing dot: `kind=job.` is every `job.*` event."""
        seq = int(last_event_id) if last_event_id and last_event_id.isdigit() else (after or 0)
        kinds = tuple(kind or ())
        viewer = getattr(request.state, "viewer", None)

        def seen(batch: list[dict]) -> list[dict]:
            if viewer is None or not batch:
                return batch
            try:  # as they are now: a stream may outlast a membership
                return access.events(access.viewer(viewer.id), batch)
            except Forbidden:
                return []

        def wanted(k: str) -> bool:
            return not kinds or any(k == w or (w.endswith(".") and k.startswith(w)) for w in kinds)

        quiet = 0.0
        while True:
            batch = await run_in_threadpool(hub.events_after, seq, 500)
            if batch:
                seq = batch[-1]["seq"]
            for event in await run_in_threadpool(seen, batch):
                if job_id and event.get("job_id") != job_id:
                    continue
                if dataset_id and event.get("dataset_id") != dataset_id:
                    continue
                if not wanted(event["kind"]):
                    continue
                yield ServerSentEvent(data=event, event=event["kind"], id=str(event["seq"]))
            if batch:
                quiet = 0.0
                continue
            await asyncio.sleep(0.25)
            quiet += 0.25
            if quiet >= PING_S:
                quiet = 0.0
                yield ServerSentEvent(comment="ping")

    if only is not None:
        api.routes[:] = [r for r in api.routes if getattr(r, "path", None) in only]
    app.include_router(api)
    if only is None and site is not None:
        _serve_site(app, site)
    return app


def _serve_site(app: FastAPI, root: Path) -> None:
    """The website's files, and `index.html` for any page address, such as
    `/datasets/{id}`: the page itself reads the address. A missing file with a
    suffix is not found, not a page; so is anything under `/api/`."""
    root = root.resolve()

    @app.api_route(
        "/api/{rest:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    def not_in_api(rest: str):
        raise HTTPException(404, "Not Found")

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str):
        index = root / "index.html"
        if not index.is_file():
            return HTMLResponse(NO_SITE, status_code=503)
        if path:
            file = (root / path).resolve()
            if file.is_relative_to(root) and file.is_file():
                return FileResponse(file)
            if "." in path.rsplit("/", 1)[-1]:
                raise HTTPException(404, "Not Found")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


# What workers on other machines reach (decision 36, as amended 2026-12-14)

WORKER_PATHS = frozenset(
    f"{API}{path}"
    for path in (
        "/health",
        "/join",
        "/jobs/{job_id}/inputs/{name}",
        "/jobs/{job_id}/{attempt}/files/{name}",
    )
)


# What a connector reaches, with its own token (`connector_api.py`)
CONNECTOR_PATHS = frozenset(
    f"{API}/connector{path}"
    for path in (
        "",
        "/description",
        "/changes",
        "/changes/{change_id}/answer",
        "/records/{kind}",
        "/records/{kind}/{source_id}",
        "/records/{kind}/compare",
    )
)
# What a share link opens, with its own token (`share_api.py`)
LINK_PATHS = frozenset(f"{API}{path}" for path in SHARED_PATHS)
# What answers without a session when sign-in is on: what a worker, a connector or a
# share link reaches, with its own token, and signing in itself. Sign-out ends whatever
# session it is given.
OPEN_PATHS = (
    WORKER_PATHS
    | CONNECTOR_PATHS
    | LINK_PATHS
    | frozenset(f"{API}{path}" for path in ("/me", "/sign-in", "/sign-in/callback", "/sign-out"))
)
_TOKENED = [compile_path(path)[0] for path in sorted(WORKER_PATHS | CONNECTOR_PATHS | LINK_PATHS)]
_OPEN = [compile_path(path)[0] for path in sorted(OPEN_PATHS)]


def make_worker_app(hub: Hub, **options) -> FastAPI:
    """The hub's app with only what a worker on another machine needs: joining with
    a one-time token, and fetching and uploading the files of the job it holds, with
    its own token. No record, list, result or event is served, nor the API's
    description. Served over HTTPS on its own address; everything else stays on
    localhost until sign-in (decision 36)."""
    options = {k: v for k, v in options.items() if k not in ("sign_in", "local_key")}
    return make_app(hub, only=WORKER_PATHS, **options)


def openapi_document() -> dict:
    """The API's description, as `/api/v1/openapi.json` gives it, made without a hub:
    the website's typed client is generated from it (web design, section 9)."""
    return make_app(None, site=None).openapi()  # type: ignore[arg-type]


if __name__ == "__main__":
    import json
    import sys

    json.dump(openapi_document(), sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
