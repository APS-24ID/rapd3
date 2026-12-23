"""What the website's status, datasets and jobs pages start from: many datasets with
their processing in one read, the queue in the order it is given out, and what needs
someone's attention (web design, sections 5.1 and 5.9).
"""

from datetime import datetime, timedelta

from pymongo import ASCENDING, DESCENDING

from rapd3.hub.models import Anticipation, Dataset, Event, Job, Result, Worker, oid
from rapd3.hub.store import Tx

RECENT = timedelta(hours=24)  # how far back ended jobs and refused signals are shown
PER_BEAMLINE = 8  # datasets shown for each beamline
MOST = 200  # of any list here
NOT_READ = {"document.blocks": 0, "document.files": 0, "document.provenance": 0}

ENDED_SHORT = ("failed", "lost", "cancelled")  # ended with no result
NEEDS_SOMEONE = ("failed", "lost")
ANSWERED = ("succeeded", "negative")


def with_processing(tx: Tx, datasets: list[Dataset]) -> list[dict]:
    """Each dataset with its jobs, oldest first, and their results by id, without the
    parts of a result no list shows."""
    ids = [d.id for d in datasets]
    jobs = tx.find(
        Job, {"dataset_id": {"$in": ids}}, sort=[("queued_at", ASCENDING), ("id", ASCENDING)]
    )
    made = [oid(j.result_id) for j in jobs if j.result_id]
    docs = tx.db[Result.collection].find({"_id": {"$in": made}}, NOT_READ, session=tx.session)
    results = {r.id: r for r in map(Result.from_doc, docs)}
    superseded = {
        r.document["supersedes"]: r.id for r in results.values() if r.document.get("supersedes")
    }
    of: dict[str, list[Job]] = {}
    for job in jobs:
        of.setdefault(job.dataset_id or "", []).append(job)
    return [
        {
            "dataset": d,
            "jobs": of.get(d.id, []),
            "results": results,
            "superseded": superseded,
        }
        for d in datasets
    ]


def _since(now: str) -> str:
    return (datetime.fromisoformat(now) - RECENT).isoformat(timespec="milliseconds")


def _named(tx: Tx, jobs: list[Job]) -> list[dict]:
    """Jobs, each with its dataset, to be called by its file's name."""
    ids = sorted({j.dataset_id for j in jobs if j.dataset_id})
    datasets = {d.id: d for d in tx.find(Dataset, {"id": {"$in": ids}})} if ids else {}
    return [{"job": j, "dataset": datasets.get(j.dataset_id)} for j in jobs]


def queue(tx: Tx, now: str) -> dict:
    """The jobs that wait, in the order they are given out: those that can start
    first, by priority then age (`Hub.ready_jobs`), then those waiting for another
    job. Then the jobs that run, and those of the last day that gave no result."""
    order = [("priority", DESCENDING), ("queued_at", ASCENDING), ("id", ASCENDING)]
    waiting = tx.find(Job, {"state": "queued"}, sort=order)
    before = sorted({j.waits_for for j in waiting if j.waits_for})
    done = {j.id for j in tx.find(Job, {"id": {"$in": before}, "state": "succeeded"})}
    waiting.sort(key=lambda j: j.waits_for is not None and j.waits_for not in done)
    running = tx.find(Job, {"state": "running"}, sort=[("started_at", ASCENDING)])
    ended = tx.find(
        Job,
        {"state": {"$in": list(ENDED_SHORT)}, "ended_at": {"$gte": _since(now)}},
        sort=[("ended_at", DESCENDING)],
        limit=MOST,
    )
    return {
        "waiting": _named(tx, waiting[:MOST]),
        "n_waiting": len(waiting),
        "running": _named(tx, running),
        "ended": _named(tx, ended),
    }


def _unanswered(tx: Tx, jobs: list[Job]) -> list[Job]:
    """Less those whose dataset the same pipeline has answered, or is on again, since."""
    left = []
    for job in jobs:
        later = {
            "dataset_id": job.dataset_id,
            "pipeline": job.pipeline,
            "queued_at": {"$gt": job.queued_at},
            "state": {"$in": [*ANSWERED, "queued", "running"]},
        }
        if job.dataset_id is None or not tx.exists(Job, later):
            left.append(job)
    return left


def attention(tx: Tx, now: str) -> dict:
    """Of the last day, the jobs that failed or were lost and not run again since,
    and the signals refused; and the jobs no worker can take, however old."""
    since = _since(now)
    bad = tx.find(
        Job,
        {"state": {"$in": list(NEEDS_SOMEONE)}, "ended_at": {"$gte": since}},
        sort=[("ended_at", DESCENDING)],
        limit=MOST,
    )
    stuck = tx.find(
        Job,
        {"state": "queued", "waiting.why": "none_can"},
        sort=[("queued_at", ASCENDING)],
        limit=MOST,
    )
    refused = tx.find(
        Event,
        {"kind": "signal.refused", "at": {"$gte": since}},
        sort=[("seq", DESCENDING)],
        limit=20,
    )
    return {"jobs": _named(tx, [*stuck, *_unanswered(tx, bad)]), "refused": refused}


def status(tx: Tx, now: str) -> dict:
    """Each beamline's newest datasets with their processing and what it is about to
    collect; the workers; the queue's length and age; and what needs attention.
    Datasets of no beamline, such as those given on the command line, come last."""
    newest = [("created", DESCENDING), ("id", DESCENDING)]
    names = tx.db[Dataset.collection].distinct("meta.beamline", session=tx.session)
    coming = tx.find(Anticipation, sort=[("received", ASCENDING), ("id", ASCENDING)])
    names = sorted({n for n in [*names, *(a.body.get("beamline") for a in coming)] if n})
    beamlines = []
    for name in [*names, None]:
        datasets = tx.find(Dataset, {"meta.beamline": name}, sort=newest, limit=PER_BEAMLINE)
        early = [a for a in coming if (a.body.get("beamline") or None) == name]
        if name or datasets or early:
            beamlines.append(
                {
                    "beamline": name,
                    "coming": early,
                    "datasets": with_processing(tx, datasets),
                }
            )
    waiting = tx.db[Job.collection].count_documents({"state": "queued"}, session=tx.session)
    oldest = tx.find_one(Job, {"state": "queued"}, sort=[("queued_at", ASCENDING)])
    workers = {"idle": 0, "busy": 0, "offline": 0}
    for w in tx.find(Worker, {"removed": None}):
        workers[w.state] = workers.get(w.state, 0) + 1
    return {
        "at": now,
        "beamlines": beamlines,
        "workers": workers,
        "waiting": waiting,
        "oldest_waiting": oldest.queued_at if oldest else None,
        "attention": attention(tx, now),
    }
