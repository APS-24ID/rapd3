import sys
import threading
import time
from pathlib import Path

import pytest

from rapd3.bus import LocalBus
from rapd3.contract.verify import verify
from rapd3.hub import FINAL, Hub, open_store
from rapd3.hub.dispatch import Dispatcher
from rapd3.worker import Worker

PERSON = {"kind": "person", "id": "u1"}
STUB_RUN = [sys.executable, str(Path(__file__).with_name("stub_run.py"))]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def place(tmp_path, stub):
    """A hub, its message layer and its results folder, all on this machine."""
    hub = Hub(open_store(tmp_path / "store.db"), pipelines=lambda n: {"stub-reduce": stub}[n])
    bus = LocalBus(tmp_path / "bus.db")
    results = tmp_path / "results"
    clock = Clock()
    dispatcher = Dispatcher(
        hub, bus, storages={"results": results}, expiry_s=2, cancel_grace_s=3, clock=clock
    )
    return hub, bus, results, dispatcher, clock


def _worker(bus, results, name="w1", **kw):
    options = {
        "results_root": results,
        "command": STUB_RUN,
        "heartbeat_s": 0.2,
        "expiry_s": 2,
        "resend_s": 1,
        "stop_grace_s": 2,
        "available": lambda: ["stub-reduce"],
    } | kw
    return Worker(name, bus, **options)


class Running:
    """A worker serving in a thread until the test ends."""

    def __init__(self, worker):
        self.worker, self.stop = worker, threading.Event()
        self.thread = threading.Thread(target=worker.serve, args=(self.stop,), daemon=True)
        self.thread.start()

    def end(self):
        self.stop.set()
        self.thread.join(20)


@pytest.fixture
def running():
    started = []

    def start(worker):
        started.append(Running(worker))
        return started[-1]

    yield start
    for r in started:
        r.end()


def _until(dispatcher, test, *, timeout=30, clock=None, step=0.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        dispatcher.tick(block_s=0.05)
        if clock is not None:
            clock.now += step
        if test():
            return
    raise AssertionError("timed out")


def _queue(hub, nxmx, **settings):
    dataset, _ = hub.add_dataset(storage="local", key=str(nxmx), first=1, last=5)
    return hub.queue_job(
        pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON, settings=settings
    )


def _state(hub, job):
    return hub.job(job.id).state


# A job from queue to result, through a worker


def test_a_worker_runs_a_job_and_the_hub_records_its_result(place, running, nxmx):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    running(_worker(bus, results))
    job = _queue(hub, nxmx)
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    done = hub.job(job.id)
    assert done.state == "succeeded", done.reason
    assert done.worker == "w1"
    document = hub.result(done.result_id)
    assert document["provenance"]["execution"]["worker"]["id"] == "w1"
    assert {f["where"]["storage"] for f in document["files"]} == {"results"}
    assert verify(document, storages={"results": results}).failed is False
    kinds = [e["kind"] for e in hub.events_after()]
    assert kinds == [
        "dataset.complete",
        "job.queued",
        "job.started",
        "job.step",
        "job.step",
        "job.finished",
    ]
    steps = [e for e in hub.events_after() if e["kind"] == "job.step"]
    assert steps[0]["summary_partial"] == {"processing": {"fraction_indexed": 0.9}}
    assert steps[1]["problem"] is not None  # the stub sends a bad type on purpose
    stream = [m.type for m in bus.entries("events")]
    assert stream == [f"event.{k}" for k in kinds]
    _until(dispatcher, lambda: hub.worker("w1").state == "idle")
    assert bus.pending("w1", "jobs:w1") == []  # acknowledged once recorded


def test_a_negative_answer_and_a_failure_come_back(place, running, nxmx):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    running(_worker(bus, results))
    no = _queue(hub, nxmx, mode="negative")
    broken = _queue(hub, nxmx, mode="failed")
    _until(dispatcher, lambda: _state(hub, broken) in FINAL)
    assert _state(hub, no) == "negative"
    failed = hub.job(broken.id)
    assert (failed.state, failed.step, failed.reason) == (
        "failed",
        "index",
        "the index step crashed",
    )


def test_a_running_job_is_cancelled_and_its_programs_stopped(place, running, nxmx):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    running(_worker(bus, results))
    job = _queue(hub, nxmx, mode="slow")
    _until(dispatcher, lambda: (results / job.dataset_id / f"{job.id}.1" / "slow.log").exists())
    hub.cancel_job(job.id, "wrong sample", by="u1")
    started = time.monotonic()
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    assert _state(hub, job) == "cancelled" and time.monotonic() - started < 8


def test_a_job_past_its_time_limit_fails(place, running, nxmx, stub):
    hub, bus, results, dispatcher, clock = place
    hub.add_worker("w1")
    running(_worker(bus, results))
    dataset, _ = hub.add_dataset(storage="local", key=str(nxmx))
    job = hub.queue_job(
        pipeline="stub-reduce",
        dataset_id=dataset.id,
        requester=PERSON,
        settings={"mode": "slow"},
        time_limit_s=60,
    )
    _until(dispatcher, lambda: _state(hub, job) == "running")
    clock.now += 61
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    done = hub.job(job.id)
    assert (done.state, done.reason) == ("failed", "time limit")


# Choosing a worker


def _ready(hub, bus, name, **ready):
    """A worker that only says it is ready: nothing runs what it is offered."""
    hub.add_worker(name)
    body = {
        "takes": ["stub-reduce"],
        "storage": {"local": "/"},
        "rank": 5,
        "min_priority": None,
        "abandoned": [],
    } | ready
    bus.add(f"worker-events:{name}", "worker.ready", body, sender=f"worker:{name}")
    bus.set_key(f"hb:{name}", "idle", 60)


def test_a_job_goes_to_the_best_ranked_idle_worker_that_qualifies(place, nxmx):
    hub, bus, _, dispatcher, _ = place
    _ready(hub, bus, "cpu", rank=8)
    _ready(hub, bus, "gpu", rank=2)
    _ready(hub, bus, "elsewhere", rank=1, storage={"beamline": "/mnt/beamline"})
    _ready(hub, bus, "other", rank=1, takes=["dimple-refine"])
    _ready(hub, bus, "picky", rank=1, min_priority=5)
    first, second = _queue(hub, nxmx), _queue(hub, nxmx)
    dispatcher.tick()
    assert (hub.job(first.id).worker, hub.job(second.id).worker) == ("gpu", "cpu")
    offer = bus.entries("jobs:gpu")[0]
    assert offer.type == "job.offer" and offer.body["job_id"] == first.id
    assert offer.body["inputs"]["dataset"]["key"] == str(nxmx)
    assert bus.entries("jobs:elsewhere") == bus.entries("jobs:other") == []
    third = _queue(hub, nxmx)
    dispatcher.tick()
    assert _state(hub, third) == "queued"  # nobody left who qualifies


def test_a_worker_whose_heartbeat_lapses_loses_its_job_to_another(place, nxmx):
    hub, bus, _, dispatcher, clock = place
    _ready(hub, bus, "w1", rank=1)
    job = _queue(hub, nxmx)
    dispatcher.tick()
    assert hub.job(job.id).worker == "w1"
    bus.delete_key("hb:w1")
    _ready(hub, bus, "w2")
    clock.now += 3
    dispatcher.tick()
    again = hub.job(job.id)
    assert (again.state, again.attempt, again.worker) == ("running", 2, "w2")
    assert hub.worker("w1").state == "offline"
    lost = [e for e in hub.events_after() if e["kind"] == "job.lost"][0]
    assert lost["requeued"] and lost["worker"] == "w1"


def test_a_late_report_from_the_old_worker_is_answered_with_a_cancel(place, nxmx):
    hub, bus, _, dispatcher, clock = place
    _ready(hub, bus, "w1", rank=1)
    job = _queue(hub, nxmx)
    dispatcher.tick()
    bus.delete_key("hb:w1")
    clock.now += 3
    dispatcher.tick()
    bus.add(
        "worker-events:w1",
        "job.progress",
        {"job_id": job.id, "attempt": 1, "step": "index", "summary_partial": None},
        sender="worker:w1",
    )
    dispatcher.tick()
    cancel = bus.entries("control:w1")[-1]
    assert cancel.type == "job.cancel" and cancel.body["attempt"] == 1


def test_a_worker_that_restarts_gives_up_offers_it_had_not_finished(place, running, nxmx):
    hub, bus, results, dispatcher, _ = place
    _ready(hub, bus, "w1")
    job = _queue(hub, nxmx)
    dispatcher.tick()
    bus.read("w1", "w1", ["jobs:w1"])  # delivered; then the worker died
    running(_worker(bus, results))
    _until(dispatcher, lambda: hub.job(job.id).attempt == 2)
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    done = hub.job(job.id)
    assert (done.state, done.attempt) == ("succeeded", 2)


def test_a_worker_refuses_an_offer_it_cannot_run(place, running, nxmx):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    w = running(_worker(bus, results))
    _until(dispatcher, lambda: hub.worker("w1").state == "idle")
    w.worker.available = lambda: []  # its pipeline was uninstalled under it
    job = _queue(hub, nxmx)
    _until(dispatcher, lambda: hub.job(job.id).attempt == 2)
    lost = [e for e in hub.events_after() if e["kind"] == "job.lost"][0]
    assert "refused by w1" in lost["reason"]


# The commands


def test_process_follows_a_job_to_its_result(place, running, nxmx):
    import io

    from rapd3.contract import ledger
    from rapd3.hub.command import follow

    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    running(_worker(bus, results))
    job = _queue(hub, nxmx)
    stop = threading.Event()
    loop = threading.Thread(target=dispatcher.serve, args=(stop,), kwargs={"block_s": 0.05})
    loop.start()
    out = io.StringIO()
    try:
        assert follow(hub, job.id, poll_s=0.05, out=out) == 0
    finally:
        stop.set()
        loop.join(10)
    lines = out.getvalue().splitlines()
    assert lines[0].endswith("queued") and "started on w1 (attempt 1)" in lines[1]
    assert "index done: 90% indexed" in lines[2]
    assert "succeeded: P 21 21 21" in lines[-2] and lines[-1].strip().startswith("result ")
    store = hub.sessions.kw["bind"].url.database
    assert [e.record_hash for e in ledger.read(Path(store))] == [
        hub.result(hub.job(job.id).result_id)["record_hash"]
    ]
