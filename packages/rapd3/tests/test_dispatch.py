import os
import sys
import threading
import time
from pathlib import Path

import pytest

from rapd3.contract.verify import verify
from rapd3.hub import FINAL, Hub, JobStateError, NotFound, open_store
from rapd3.hub.dispatch import Dispatcher
from rapd3.runner.programs import probe_version
from rapd3.worker import Worker
from rapd3.worker.storage import Storage

PERSON = {"kind": "person", "id": "u1"}
STUB: dict[str, type] = {}  # the stub pipeline, by name, set by `place`
STUB_RUN = [sys.executable, str(Path(__file__).with_name("stub_run.py"))]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def place(tmp_path, stub, new_bus):
    """A hub, its message layer and its results folder; the whole suite runs on each
    message layer in turn, local and Redis."""
    STUB["stub-reduce"] = stub
    hub = Hub(open_store(), pipelines=lambda n: {"stub-reduce": stub}[n])
    bus = new_bus()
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
        "find": lambda n: STUB[n],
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


@pytest.fixture
def own_input():
    """This process with an input of its own, as one started from a terminal has."""
    kept, (end, other) = os.dup(0), os.pipe()
    os.dup2(end, 0)
    yield
    os.dup2(kept, 0)
    for fd in (kept, end, other):
        os.close(fd)


NO_INPUT = "import os; assert os.path.samestat(os.fstat(0), os.stat(os.devnull)), 'an input'"


def test_a_job_is_not_given_the_worker_s_input(place, running, nxmx, own_input, tmp_path):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    checked = tmp_path / "checked.py"
    checked.write_text(
        f"{NO_INPUT}\nimport runpy, sys\nsys.argv = sys.argv[1:]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    running(_worker(bus, results, command=[sys.executable, str(checked), STUB_RUN[1]]))
    job = _queue(hub, nxmx)
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    assert hub.job(job.id).state == "succeeded", hub.job(job.id).reason


def test_a_program_asked_its_version_is_not_given_the_worker_s_input(own_input):
    asked = [sys.executable, "-c", f"{NO_INPUT}; print('1.2')"]
    assert probe_version(asked, lambda said: said) == "1.2"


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


def test_a_job_run_to_correct_a_result_supersedes_it(place, running, nxmx):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    running(_worker(bus, results))
    wrong = _queue(hub, nxmx)
    _until(dispatcher, lambda: _state(hub, wrong) == "succeeded")
    old = hub.job(wrong.id).result_id

    def correct(**settings):
        return hub.queue_job(
            pipeline="stub-reduce",
            dataset_id=wrong.dataset_id,
            requester=PERSON,
            settings=settings,
            supersedes=old,
        )

    failed = correct(mode="failed")  # no result, so nothing is corrected
    _until(dispatcher, lambda: _state(hub, failed) == "failed")
    assert hub.result_context(old)["superseded_by"] is None
    right = correct(mode="negative")
    twice = correct()
    _until(dispatcher, lambda: _state(hub, right) in FINAL and _state(hub, twice) in FINAL)
    new = hub.job(right.id).result_id
    assert _state(hub, right) == "negative" and hub.result(new)["supersedes"] == old
    assert hub.result_context(old)["superseded_by"] == new
    assert hub.dataset_processing(wrong.dataset_id)["superseded"] == {old: new}
    # Both stay, and a result is corrected once.
    assert hub.result(old)["supersedes"] is None
    assert _state(hub, twice) == "failed" and "already superseded" in hub.job(twice.id).reason
    with pytest.raises(JobStateError, match="already superseded"):
        correct()


def test_a_job_corrects_only_a_result_on_its_dataset(place, running, nxmx, tmp_path):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    running(_worker(bus, results))
    done = _queue(hub, nxmx)
    _until(dispatcher, lambda: _state(hub, done) == "succeeded")
    other, _ = hub.add_dataset(storage="local", key="/data/other.h5", first=1, last=5)
    ask = {"pipeline": "stub-reduce", "dataset_id": other.id, "requester": PERSON}
    with pytest.raises(JobStateError, match="on dataset"):
        hub.queue_job(**ask, supersedes=hub.job(done.id).result_id)
    with pytest.raises(NotFound):
        hub.queue_job(**ask, supersedes="0" * 24)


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


def test_a_job_its_worker_stops_for_is_queued_again_not_cancelled(place, running, nxmx):
    # A worker stopping (a restart, a shutdown) is no fault of the job's.
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    serving = running(_worker(bus, results))
    job = _queue(hub, nxmx, mode="slow")
    _until(dispatcher, lambda: (results / job.dataset_id / f"{job.id}.1" / "slow.log").exists())
    serving.stop.set()
    _until(dispatcher, lambda: hub.job(job.id).attempt == 2)
    serving.thread.join(20)
    again = hub.job(job.id)
    assert (again.state, again.attempt, again.worker) == ("queued", 2, None)
    lost = [e for e in hub.events_after(job_id=job.id) if e["kind"] == "job.lost"]
    assert lost[-1]["requeued"] and "the worker is stopping" in lost[-1]["reason"]


def test_an_interrupted_attempt_is_queued_again_even_past_its_retries(place, nxmx):
    hub, bus, _, dispatcher, _ = place
    dispatcher.retries = 0
    hub.add_worker("w1")
    job = _queue(hub, nxmx)
    hub.start_job(job.id, "w1")
    report = {"job_id": job.id, "attempt": 1, "outcome": "interrupted", "reason": "stopping"}
    dispatcher._finished("w1", report)
    assert (hub.job(job.id).state, hub.job(job.id).attempt) == ("queued", 2)
    dispatcher._finished("w1", report)  # the same report again changes nothing
    assert (hub.job(job.id).state, hub.job(job.id).attempt) == ("queued", 2)


def test_a_cancel_left_for_an_earlier_attempt_does_not_stop_the_running_one(place, running, nxmx):
    # The hub answers each repeated report of a lost attempt with a cancel; one can
    # still be waiting when the worker starts the next attempt of the same job.
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    running(_worker(bus, results))
    job = _queue(hub, nxmx, mode="slow")
    _until(dispatcher, lambda: (results / job.dataset_id / f"{job.id}.1" / "slow.log").exists())
    stale = {"job_id": job.id, "attempt": 0, "reason": "no longer yours"}
    dispatcher._control("w1", "job.cancel", stale)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        dispatcher.tick()
        time.sleep(0.05)
    assert _state(hub, job) == "running"
    hub.cancel_job(job.id, "wrong sample", by="u1")  # its own attempt's cancel still works
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    assert _state(hub, job) == "cancelled"


def test_a_heartbeat_read_before_a_job_was_taken_does_not_overwrite_the_jobs(tmp_path):
    # The heartbeat thread reads what the worker holds, then writes it: a beat that
    # read "idle" just before the worker took a job must not land after the job's.
    class SlowBus:
        def __init__(self):
            self.values, self.inside, self.go = [], threading.Event(), threading.Event()

        def set_key(self, key, value, ttl_s=None):
            if not self.values and value == "idle":
                self.inside.set()
                self.go.wait(5)
            self.values.append(value)

    bus = SlowBus()
    worker = Worker("w1", bus, results_root=tmp_path, available=lambda: [])
    beat = threading.Thread(target=worker._beat_once)
    beat.start()
    assert bus.inside.wait(5)  # the beat has read "idle" and is writing it
    take = threading.Thread(target=worker._hold, args=("j:1",))
    take.start()
    time.sleep(0.1)
    bus.go.set()
    beat.join(5)
    take.join(5)
    assert bus.values[-1] == "j:1"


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
    # Running on the worker, not only offered: a jump past the heartbeat expiry before
    # the worker takes the offer rightly judges the offer lost.
    _until(dispatcher, lambda: (results / job.dataset_id / f"{job.id}.1" / "slow.log").exists())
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


def test_a_worker_takes_images_only_once_it_can_read_them(place, running, nxmx, tmp_path):
    """As at boot, when it may start before its storage is mounted."""
    hub, bus, results, dispatcher, _ = place
    mount = tmp_path / "mount"
    mount.mkdir()
    worker = _worker(bus, results, storage={"beam": str(mount)}, storage_s=0.1)
    running(worker)
    dataset, _ = hub.add_dataset(storage="beam", key=nxmx.name, first=1, last=5)
    hub.add_worker("w1")
    job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    _until(dispatcher, lambda: hub.worker("w1").ready)
    assert hub.worker("w1").ready["storage"] == {}
    dispatcher.tick()
    assert _state(hub, job) == "queued"
    assert f"cannot read beam now: {mount} is empty" in str(hub.job(job.id).waiting)
    for file in nxmx.parent.glob("*"):
        if file.is_file():
            (mount / file.name).symlink_to(file)
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    assert (_state(hub, job), hub.job(job.id).attempt) == ("succeeded", 1)


def test_an_offer_whose_images_have_gone_is_refused(place, tmp_path):
    _hub, bus, results, _, _ = place
    worker = _worker(bus, results, storage={"beam": str(tmp_path / "gone")})
    body = {
        "job_id": "j",
        "attempt": 1,
        "pipeline": "stub-reduce",
        "inputs": {"dataset": {"storage": "beam", "key": "x.h5"}},
    }
    bus.add(worker.jobs, "job.offer", body, sender="hub")
    [offer] = bus.read("w1", "w1", [worker.jobs], block_s=1)
    worker.run_offer(offer, threading.Event())
    [said] = bus.entries("worker-events:w1")
    assert said.type == "job.refused" and "No such file" in said.body["reason"]


def test_a_storage_that_does_not_answer_is_not_waited_for_again(monkeypatch):
    go, asked = threading.Event(), []

    def hang(mount):
        asked.append(mount)
        go.wait(10)

    monkeypatch.setattr("rapd3.worker.storage._look", hang)
    storage = Storage({"beam": "/beam"}, wait_s=0.05)
    assert storage.look() and storage.unread == {"beam": "/beam does not answer"}
    assert not storage.look() and asked == ["/beam"]
    go.set()
    storage._looking["beam"].join(5)
    assert storage.look() and storage.read == {"beam": "/beam"}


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


class Flaky:
    """A message layer that can be taken away, as Redis is when it stays down for
    longer than the retries: every operation fails until it is back."""

    def __init__(self, bus):
        self.bus, self.away = bus, False

    def __getattr__(self, name):
        operation = getattr(self.bus, name)

        def call(*args, **kwargs):
            if self.away:
                raise ConnectionError("the message layer is away")
            return operation(*args, **kwargs)

        return call


def test_a_worker_whose_message_layer_fails_mid_job_stops_it_and_takes_the_next(place, nxmx):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    flaky = Flaky(bus)
    worker = _worker(flaky, results)
    stop = threading.Event()
    serving = threading.Thread(
        target=worker.serve, args=(stop,), kwargs={"again_s": 0.2}, daemon=True
    )
    serving.start()
    try:
        job = _queue(hub, nxmx, mode="slow")
        _until(dispatcher, lambda: worker.child is not None)
        child = worker.child
        flaky.away = True
        deadline = time.monotonic() + 20
        while worker.holding is not None:
            assert time.monotonic() < deadline, "the worker still holds the job"
            time.sleep(0.05)
        assert child.poll() is not None  # the job's process was stopped, not left running
        flaky.away = False
        # It says it abandoned the job, beats `idle` again, and is given the next attempt.
        _until(dispatcher, lambda: hub.job(job.id).attempt == 2 and worker.child is not None)
        assert worker.holding == f"{job.id}:2"
    finally:
        stop.set()  # the hub goes on answering, so the worker's last report is confirmed
        _until(dispatcher, lambda: not serving.is_alive())


def test_reports_read_with_one_the_hub_failed_on_are_acted_on_at_the_next_tick(place):
    """Two reports come in one read; acknowledging the first fails. The second was
    delivered with it, so no later read gives it: it must come from what is pending."""
    hub, bus, _, dispatcher, _ = place
    _ready(hub, bus, "w1")
    _ready(hub, bus, "w2")
    fails = [1]

    class AckFails(Flaky):
        def ack(self, *args):
            if fails:
                fails.pop()
                raise ConnectionError("the message layer is away")
            return self.bus.ack(*args)

    dispatcher.bus = AckFails(bus)
    with pytest.raises(ConnectionError):
        dispatcher.tick()
    assert sorted(w.state for w in hub.workers()) == ["idle", "offline"]
    dispatcher.tick()
    assert [w.state for w in hub.workers()] == ["idle", "idle"]
    assert bus.pending("hub", "worker-events:w1") == bus.pending("hub", "worker-events:w2") == []


def test_a_ready_said_before_a_jobs_offer_does_not_lose_the_job(place, nxmx):
    """A worker says it is ready; before the hub reads that, the hub offers it a job.
    The message says nothing of the job, which the worker has yet to take: it used to
    cost the job an attempt, and a job on its second attempt was ended as lost."""
    hub, bus, _, dispatcher, _ = place
    _ready(hub, bus, "w1")
    dispatcher.tick()
    again = dict(hub.worker("w1").ready)
    bus.add("worker-events:w1", "worker.ready", again, sender="worker:w1")
    time.sleep(0.01)  # Redis orders entries by the millisecond
    job = _queue(hub, nxmx)
    assert dispatcher.assign() == 1  # offered before the second `ready` is read
    dispatcher.tick()
    held = hub.job(job.id)
    assert (held.state, held.attempt, hub.worker("w1").state) == ("running", 1, "busy")
    time.sleep(0.01)
    bus.add("worker-events:w1", "worker.ready", again, sender="worker:w1")
    dispatcher.read_reports()  # said after the offer: the worker does not have the job
    assert hub.job(job.id).attempt == 2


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


# Why a job waits, and what workers have


def _waiting(hub, job):
    return hub.job(job.id).waiting


def test_a_job_no_worker_can_take_says_why_worker_by_worker(place, nxmx):
    hub, bus, _, dispatcher, _ = place
    job = _queue(hub, nxmx)
    dispatcher.tick()
    assert _waiting(hub, job) == {
        "why": "none_can",
        "message": "the pool has no workers",
        "workers": {},
    }
    _ready(hub, bus, "old", takes=[], cannot={"stub-reduce": "mxi 1.2.0 is below 1.3.5"})
    _ready(hub, bus, "far", storage={"beamline": "/mnt"})
    _ready(hub, bus, "picky", min_priority=5)
    dispatcher.tick()
    waiting = _waiting(hub, job)
    assert waiting["why"] == "none_can"
    assert waiting["message"] == "no worker in the pool can take stub-reduce"
    assert waiting["workers"] == {
        "old": "mxi 1.2.0 is below 1.3.5",
        "far": "does not read local",
        "picky": "takes priority 5 and above",
    }
    events = [e for e in hub.events_after() if e["kind"] == "job.waiting"]
    assert len(events) == 2  # once per change, not once per tick
    dispatcher.tick()
    assert len([e for e in hub.events_after() if e["kind"] == "job.waiting"]) == 2


def test_a_job_waiting_for_a_busy_worker_says_so_and_is_offered_when_it_is_free(place, nxmx):
    hub, bus, _, dispatcher, _ = place
    _ready(hub, bus, "w1")
    first, second = _queue(hub, nxmx), _queue(hub, nxmx)
    dispatcher.tick()
    assert hub.job(first.id).worker == "w1"
    assert _waiting(hub, second) == {
        "why": "busy",
        "message": "1 worker that can take it is busy",
        "workers": {"w1": "busy"},
    }
    dispatcher.tick()
    assert _waiting(hub, second)["workers"] == {"w1": f"busy with job {first.id}"}
    bus.delete_key("hb:w1")
    hub.set_worker("w1", "idle", ready=hub.worker("w1").ready)
    dispatcher.tick()
    assert _waiting(hub, second)["why"] == "offline"


def test_a_worker_reports_its_programs_and_staff_hear_when_they_change(place, nxmx):
    hub, bus, _, dispatcher, _ = place
    programs = {"mxi": {"path": "/opt/mxi", "version": "1.3.5", "probed": "x"}}
    _ready(hub, bus, "w1", has={"programs": programs})
    dispatcher.tick()
    assert hub.worker("w1").ready["has"]["programs"]["mxi"]["version"] == "1.3.5"
    assert [e for e in hub.events_after() if e["kind"] == "pool.versions_changed"] == []
    newer = {"mxi": {"path": "/opt/mxi", "version": "1.4.0", "probed": "y"}}
    _ready(hub, bus, "w1", has={"programs": newer})
    dispatcher.tick()
    changed = [e for e in hub.events_after() if e["kind"] == "pool.versions_changed"]
    assert len(changed) == 1 and changed[0]["worker"] == "w1"
    assert changed[0]["changes"] == [{"program": "mxi", "old": "1.3.5", "new": "1.4.0"}]
    assert changed[0]["dataset_id"] is None and changed[0]["job_id"] is None
    _ready(
        hub,
        bus,
        "w1",
        takes=[],
        has={"programs": newer},
        cannot={"stub-reduce": "mxi 1.2.0 is below 1.3.5"},
    )
    dispatcher.tick()
    changed = [e for e in hub.events_after() if e["kind"] == "pool.versions_changed"]
    assert changed[-1]["below_minimum"] == {"stub-reduce": "mxi 1.2.0 is below 1.3.5"}


def test_a_real_worker_says_what_it_cannot_run(place, running):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    running(_worker(bus, results, takes=["stub-reduce", "mxi-reduce"]))
    _until(dispatcher, lambda: hub.worker("w1").state == "idle")
    ready = hub.worker("w1").ready
    assert ready["takes"] == ["stub-reduce"]
    assert ready["cannot"] == {"mxi-reduce": "not installed"}
    assert "programs" in ready["has"]


# Holding an important job for the best worker


def test_an_important_job_waits_for_a_busy_better_worker_up_to_its_hold(place, nxmx):
    hub, bus, _, dispatcher, clock = place
    dispatcher.holds, dispatcher.hold_priority = {"stub-reduce": 20}, 5
    _ready(hub, bus, "gpu", rank=1)
    _ready(hub, bus, "cpu", rank=8)
    first = _queue(hub, nxmx)
    dispatcher.tick()
    assert hub.job(first.id).worker == "gpu"
    dataset = hub.job(first.id).dataset_id
    urgent = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset, requester=PERSON, priority=5)
    background = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset, requester=PERSON)
    dispatcher.tick()
    assert _state(hub, urgent) == "queued"
    assert _waiting(hub, urgent)["why"] == "held"
    assert _waiting(hub, urgent)["message"] == "held up to 20 s for a worker of rank 1"
    assert hub.job(background.id).worker == "cpu"  # below the hold priority: no wait
    clock.now += 19
    dispatcher.tick()
    assert _state(hub, urgent) == "queued"


def test_a_held_job_goes_to_a_worse_worker_when_its_hold_runs_out(place, nxmx):
    hub, bus, _, dispatcher, clock = place
    dispatcher.holds = {"stub-reduce": 20}
    _ready(hub, bus, "gpu", rank=1)
    _ready(hub, bus, "cpu", rank=8)
    first, second = _queue(hub, nxmx), _queue(hub, nxmx)
    dispatcher.tick()
    assert hub.job(first.id).worker == "gpu" and _state(hub, second) == "queued"
    clock.now += 21
    dispatcher.tick()
    assert hub.job(second.id).worker == "cpu"


def test_a_job_is_not_held_when_the_best_worker_is_free_or_gone(place, nxmx):
    hub, bus, _, dispatcher, _ = place
    dispatcher.holds = {"stub-reduce": 20}
    _ready(hub, bus, "cpu", rank=8)
    _ready(hub, bus, "gpu", rank=1, takes=[])  # cannot run it: does not count
    job = _queue(hub, nxmx)
    dispatcher.tick()
    assert hub.job(job.id).worker == "cpu"


# Redis restarting at the worst moment (M3, done when)


def test_redis_restarted_between_a_finish_and_its_confirmation_loses_no_result(
    tmp_path, stub, own_redis, running, nxmx
):
    from rapd3.bus.redis_bus import RedisBus

    STUB["stub-reduce"] = stub
    hub = Hub(open_store(), pipelines=lambda n: {"stub-reduce": stub}[n])
    bus = RedisBus(own_redis.url, prefix="rapd3:t:", retry_s=30)
    results = tmp_path / "results"
    dispatcher = Dispatcher(hub, bus, storages={"results": results}, expiry_s=15)
    hub.add_worker("w1")
    worker_bus = RedisBus(own_redis.url, prefix="rapd3:t:", retry_s=30)
    running(_worker(worker_bus, results, expiry_s=15))
    job = _queue(hub, nxmx)
    _until(dispatcher, lambda: _state(hub, job) == "running")
    # The hub stops reading; the worker finishes and waits for the confirmation.
    deadline = time.monotonic() + 30
    while not any(m.type == "job.finished" for m in bus.entries("worker-events:w1")):
        assert time.monotonic() < deadline, "the worker never finished"
        time.sleep(0.05)
    assert _state(hub, job) == "running"
    own_redis.restart(down_s=1.0)  # killed: only what the append-only file kept survives
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    done = hub.job(job.id)
    assert done.state == "succeeded", done.reason
    assert len([e for e in hub.events_after() if e["kind"] == "job.finished"]) == 1
    _until(dispatcher, lambda: hub.worker("w1").state == "idle")
    assert bus.pending("w1", "jobs:w1") == []  # acknowledged only once recorded


@pytest.mark.parametrize("lost", [False, True], ids=["finish-replicated", "finish-lost"])
def test_a_failover_between_a_finish_and_its_confirmation_loses_no_result(
    tmp_path, stub, own_cluster, running, nxmx, lost
):
    """The master is killed after the worker's `job.finished` and before the hub's
    `job.recorded`. Replication is asynchronous, so the new master may hold the finish
    or not: with `lost`, it does not (removed from the new master, as the tail a
    failover drops), and the worker's resending must bring it."""
    import redis as redis_py

    from rapd3.bus.redis_bus import RedisBus

    STUB["stub-reduce"] = stub
    hub = Hub(open_store(), pipelines=lambda n: {"stub-reduce": stub}[n])
    bus = RedisBus(own_cluster.url, prefix="rapd3:t:", retry_s=30)
    results = tmp_path / "results"
    dispatcher = Dispatcher(hub, bus, storages={"results": results}, expiry_s=15)
    hub.add_worker("w1")
    worker_bus = RedisBus(own_cluster.url, prefix="rapd3:t:", retry_s=30)
    running(_worker(worker_bus, results, expiry_s=15))
    job = _queue(hub, nxmx)
    _until(dispatcher, lambda: _state(hub, job) == "running")
    # The hub stops reading; the worker finishes and waits for the confirmation.
    deadline = time.monotonic() + 30
    while not any(m.type == "job.finished" for m in bus.entries("worker-events:w1")):
        assert time.monotonic() < deadline, "the worker never finished"
        time.sleep(0.05)
    assert _state(hub, job) == "running"
    assert bus.redis.wait(2, 2000) == 2  # the finish is on both replicas
    new = own_cluster.failover(kill=True)
    if lost:
        on_new = redis_py.Redis(port=new, decode_responses=True)
        finished = [
            entry_id
            for entry_id, fields in on_new.xrange("rapd3:t:worker-events:w1")
            if fields["type"] == "job.finished"
        ]
        assert finished and on_new.xdel("rapd3:t:worker-events:w1", *finished) == len(finished)
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    done = hub.job(job.id)
    assert done.state == "succeeded", done.reason
    assert len([e for e in hub.events_after() if e["kind"] == "job.finished"]) == 1
    _until(dispatcher, lambda: hub.worker("w1").state == "idle")
    assert bus.pending("w1", "jobs:w1") == []  # acknowledged only once recorded
    assert verify(hub.result(done.result_id), storages={"results": results}).failed is False


def test_a_finished_job_judged_lost_meanwhile_is_given_up_and_run_again(place, running, nxmx):
    hub, bus, results, dispatcher, _ = place
    hub.add_worker("w1")
    running(_worker(bus, results))
    job = _queue(hub, nxmx)
    _until(dispatcher, lambda: _state(hub, job) == "running")
    deadline = time.monotonic() + 30
    while not any(m.type == "job.finished" for m in bus.entries("worker-events:w1")):
        assert time.monotonic() < deadline, "the worker never finished"
        time.sleep(0.05)
    hub.mark_lost(job.id, 1, retry=True, why="judged lost while its finish waited")
    # The hub drops the old attempt's report and answers with a cancel; the worker
    # gives the old attempt up, says it is ready, and runs the new one.
    _until(dispatcher, lambda: _state(hub, job) in FINAL)
    done = hub.job(job.id)
    assert (done.state, done.attempt, done.worker) == ("succeeded", 2, "w1")
