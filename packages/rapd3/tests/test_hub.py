import json

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext

from rapd3.contract import ledger
from rapd3.contract.verify import verify
from rapd3.hub import BadSettings, Hub, JobStateError, NotFound, StaleReport, open_store
from rapd3.hub.models import Base
from rapd3.hub.store import current_revision, head_revision
from rapd3.ids import is_id, new_id
from rapd3.runner.job import run_job

PERSON = {"kind": "person", "id": "u1"}


@pytest.fixture
def hub(tmp_path, stub):
    pipelines = {"stub-reduce": stub}

    def find(name):
        if name not in pipelines:
            raise LookupError(f"no pipeline {name!r}")
        return pipelines[name]

    return Hub(open_store(tmp_path / "hub" / "store.db"), pipelines=find)


@pytest.fixture
def dataset(hub, nxmx):
    found, _ = hub.add_dataset(storage="local", key=str(nxmx), first=1, last=5)
    return found


def _run(hub, job, nxmx, workdir, worker="w1", **settings):
    """What a worker does with a job it was given: run it, and report the outcome."""
    hub.start_job(job.id, worker)
    offer = {
        "job_id": job.id,
        "requester": job.requester,
        "settings": job.settings | settings,
        "dataset": {"dataset_id": job.dataset_id, "master": str(nxmx), "first": 1, "last": 5},
    }
    done = run_job(
        hub.find_pipeline(job.pipeline), offer, workdir, storage="local", worker_id=worker
    )
    files = {p.name: p for p in workdir.iterdir()}
    if done.outcome == "failed":
        return hub.finish_job(
            job.id,
            job.attempt,
            worker,
            "failed",
            step=done.document["step"],
            reason=done.document["reason"],
        )
    return hub.finish_job(
        job.id, job.attempt, worker, done.outcome, document=done.document, files=files
    )


def _kinds(hub, after=0):
    return [(e["kind"], e.get("outcome")) for e in hub.events_after(after)]


# The store


def test_ids_are_object_ids():
    ids = {new_id() for _ in range(1000)}
    assert len(ids) == 1000 and all(is_id(i) for i in ids)


def test_store_is_migrated_on_opening_and_matches_the_tables(tmp_path):
    sessions = open_store(tmp_path / "s.db")
    engine = sessions.kw["bind"]
    assert current_revision(engine) == head_revision() == "0006"
    with engine.connect() as c:
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
        assert c.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert c.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    open_store(tmp_path / "s.db")  # opening again changes nothing


# Datasets


def test_a_repeated_signal_finds_the_same_dataset(hub):
    first, new = hub.add_dataset(
        storage="beamline", key="a/x_master.h5", source="sender:C", source_dataset_id="run-7"
    )
    assert new and is_id(first.id)
    again, new = hub.add_dataset(storage="beamline", key="a/x_master.h5")
    assert not new and again.id == first.id
    copy, new = hub.add_dataset(
        storage="archive", key="x/x_master.h5", source="sender:C", source_dataset_id="run-7"
    )
    assert not new and copy.id == first.id
    assert [(loc.storage, loc.original) for loc in hub.dataset(first.id).locations] == [
        ("beamline", True),
        ("archive", False),
    ]
    assert _kinds(hub) == [("dataset.complete", None)]


# A job from queue to result


def test_a_job_runs_and_its_result_is_recorded_in_the_ledger(hub, dataset, nxmx, tmp_path):
    job = hub.queue_job(
        pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON, standard=True
    )
    assert job.state == "queued" and job.question == "reduce" and is_id(job.id)
    assert [j.id for j in hub.ready_jobs()] == [job.id]
    done = _run(hub, job, nxmx, tmp_path / "work")
    assert done.state == "succeeded" and done.result_id
    document = hub.result(done.result_id)
    assert document["job_id"] == job.id
    assert verify(document, storages={"local": tmp_path / "work"}).failed is False
    entries = hub.ledger()
    assert [e.record_hash for e in entries] == [document["record_hash"]]
    assert ledger.check(entries) == []
    assert _kinds(hub) == [
        ("dataset.complete", None),
        ("job.queued", None),
        ("job.started", None),
        ("job.finished", "succeeded"),
    ]
    finished = hub.events_after(3)[0]
    assert finished["result_id"] == done.result_id and finished["standard"] is True
    assert finished["summary"]["resolution"] == document["summary"]["resolution"]
    assert finished["dataset_id"] == dataset.id and finished["attempt"] == 1
    assert hub.ready_jobs() == []


def test_the_ledger_chains_results_in_order(hub, dataset, nxmx, tmp_path):
    for i in range(3):
        job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
        _run(hub, job, nxmx, tmp_path / f"w{i}")
    entries = hub.ledger()
    assert [e.seq for e in entries] == [1, 2, 3] and ledger.check(entries) == []


def test_steps_carry_the_summary_so_far_checked_for_types(hub, dataset):
    job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    hub.start_job(job.id, "w1")
    hub.record_step(job.id, 1, "w1", "index", "finished", {"processing": {"fraction_indexed": 0.9}})
    hub.record_step(
        job.id, 1, "w1", "scale", "finished", {"processing": {"fraction_indexed": "most"}}
    )
    steps = [e for e in hub.events_after() if e["kind"] == "job.step"]
    assert steps[0]["summary_partial"] == {"processing": {"fraction_indexed": 0.9}}
    assert steps[1]["summary_partial"] is None and "fraction_indexed" in steps[1]["problem"]
    held = hub.job(job.id)
    assert held.step == "scale" and held.partial == {"processing": {"fraction_indexed": 0.9}}


def test_settings_are_checked_before_a_job_is_queued(hub, dataset):
    with pytest.raises(BadSettings, match="stub-reduce: nope"):
        hub.queue_job(
            pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON, settings={"nope": 1}
        )
    with pytest.raises(LookupError):
        hub.queue_job(pipeline="no-such", requester=PERSON)
    with pytest.raises(NotFound):
        hub.queue_job(pipeline="stub-reduce", dataset_id=new_id(), requester=PERSON)


def test_a_negative_answer_is_recorded_with_its_reason(hub, dataset, nxmx, tmp_path):
    job = hub.queue_job(
        pipeline="stub-reduce",
        dataset_id=dataset.id,
        requester=PERSON,
        settings={"mode": "negative"},
    )
    done = _run(hub, job, nxmx, tmp_path / "w")
    assert done.state == "negative"
    assert hub.result(done.result_id)["summary"]["negative"]["reason"] == "could_not_index"
    assert len(hub.ledger()) == 1


def test_a_failure_is_recorded_with_its_step_and_reason(hub, dataset, nxmx, tmp_path):
    job = hub.queue_job(
        pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON, settings={"mode": "failed"}
    )
    done = _run(hub, job, nxmx, tmp_path / "w")
    assert (done.state, done.step, done.reason) == ("failed", "index", "the index step crashed")
    assert done.result_id is None and hub.ledger() == []


def test_a_result_that_fails_the_check_is_not_recorded(hub, dataset, nxmx, tmp_path):
    job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    hub.start_job(job.id, "w1")
    work = tmp_path / "w"
    out = run_job(
        hub.find_pipeline("stub-reduce"),
        {
            "job_id": job.id,
            "requester": PERSON,
            "settings": {},
            "dataset": {"dataset_id": dataset.id, "master": str(nxmx)},
        },
        work,
    )
    files = {p.name: p for p in work.iterdir() if p.name != "merged.mtz"}  # one not uploaded
    done = hub.finish_job(job.id, 1, "w1", "succeeded", document=out.document, files=files)
    assert done.state == "failed" and done.step == "result"
    assert "merged.mtz" in done.reason and hub.ledger() == []


def test_a_result_for_another_job_is_refused(hub, dataset, nxmx, tmp_path):
    first = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    _run(hub, first, nxmx, tmp_path / "w1")
    document = hub.result(hub.job(first.id).result_id)
    second = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    hub.start_job(second.id, "w2")
    files = {p.name: p for p in (tmp_path / "w1").iterdir()}
    done = hub.finish_job(second.id, 1, "w2", "succeeded", document=document, files=files)
    assert done.state == "failed" and f"names job {first.id}" in done.reason


# Reports from the wrong place, and repeats


def test_a_repeated_report_changes_nothing(hub, dataset, nxmx, tmp_path):
    job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    done = _run(hub, job, nxmx, tmp_path / "w")
    events = len(hub.events_after())
    again = hub.finish_job(
        job.id,
        1,
        "w1",
        "succeeded",
        document=hub.result(done.result_id),
        files={p.name: p for p in (tmp_path / "w").iterdir()},
    )
    assert again.result_id == done.result_id
    assert len(hub.events_after()) == events and len(hub.ledger()) == 1


def test_reports_from_a_worker_not_holding_the_job_are_dropped(hub, dataset):
    job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    with pytest.raises(StaleReport):
        hub.record_step(job.id, 1, "w1", "index", "started")  # not started yet
    hub.start_job(job.id, "w1")
    with pytest.raises(StaleReport):
        hub.record_step(job.id, 1, "w2", "index", "started")
    with pytest.raises(StaleReport):
        hub.finish_job(job.id, 2, "w1", "failed", step="x", reason="y")
    with pytest.raises(JobStateError):
        hub.start_job(job.id, "w2")


# Lost, cancelled, and jobs waiting on others


def test_a_lost_job_is_queued_again_as_a_new_attempt(hub, dataset, nxmx, tmp_path):
    job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    hub.start_job(job.id, "w1")
    again = hub.mark_lost(job.id, 1, retry=True, why="heartbeat lapsed")
    assert (again.state, again.attempt, again.worker) == ("queued", 2, None)
    with pytest.raises(StaleReport):  # the first worker comes back
        hub.finish_job(job.id, 1, "w1", "failed", step="x", reason="y")
    done = _run(hub, hub.job(job.id), nxmx, tmp_path / "w", worker="w2")
    assert done.state == "succeeded" and done.attempt == 2
    lost = [e for e in hub.events_after() if e["kind"] == "job.lost"][0]
    assert lost["requeued"] and lost["worker"] == "w1" and lost["lost_attempt"] == 1


def test_jobs_wait_for_the_job_before_them(hub, dataset, nxmx, tmp_path):
    first = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    then = hub.queue_job(
        pipeline="stub-reduce",
        dataset_id=dataset.id,
        requester=PERSON,
        waits_for=first.id,
        priority=10,
    )
    assert [j.id for j in hub.ready_jobs()] == [first.id]
    with pytest.raises(JobStateError, match="waits for"):
        hub.start_job(then.id, "w2")
    _run(hub, first, nxmx, tmp_path / "w")
    assert [j.id for j in hub.ready_jobs()] == [then.id]


def test_jobs_waiting_on_one_that_ends_without_an_answer_are_cancelled(hub, dataset):
    first = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    then = hub.queue_job(
        pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON, waits_for=first.id
    )
    after = hub.queue_job(
        pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON, waits_for=then.id
    )
    hub.start_job(first.id, "w1")
    hub.mark_lost(first.id, 1, retry=False, why="heartbeat lapsed twice")
    assert hub.job(first.id).state == "lost"
    for waiting in (then, after):
        held = hub.job(waiting.id)
        assert held.state == "cancelled" and "ended" in held.reason
    with pytest.raises(JobStateError):
        hub.queue_job(pipeline="stub-reduce", requester=PERSON, waits_for=first.id)


def test_cancelling(hub, dataset):
    queued = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    assert hub.cancel_job(queued.id, "not needed", by="u1").state == "cancelled"
    with pytest.raises(JobStateError):
        hub.cancel_job(queued.id, "again", by="u1")
    running = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    hub.start_job(running.id, "w1")
    asked = hub.cancel_job(running.id, "wrong sample", by="u1")
    assert asked.state == "running" and asked.cancel_requested == "wrong sample (by u1)"
    done = hub.finish_job(running.id, 1, "w1", "cancelled", step="integrate")
    assert done.state == "cancelled" and done.cancel_requested is None
    silent = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    hub.start_job(silent.id, "w1")
    with pytest.raises(JobStateError):
        hub.cancel_unanswered(silent.id)
    hub.cancel_job(silent.id, "stop", by="u1")
    gone = hub.cancel_unanswered(silent.id)
    assert gone.state == "cancelled" and "did not answer" in gone.reason


def test_ready_jobs_are_most_important_first_then_oldest(hub, dataset):
    jobs = [
        hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON, priority=p)
        for p in (0, 5, 0, 5)
    ]
    assert [j.id for j in hub.ready_jobs()] == [jobs[1].id, jobs[3].id, jobs[0].id, jobs[2].id]


# The event log


def test_listeners_hear_each_event_after_it_is_recorded(hub, dataset):
    heard = []
    hub.listeners.append(lambda e: heard.append((e["seq"], len(hub.events_after(e["seq"] - 1)))))
    hub.listeners.append(lambda e: 1 / 0)  # a failing listener spoils nothing
    job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    hub.start_job(job.id, "w1")
    assert heard == [(2, 1), (3, 1)]


def test_events_are_read_in_pages_by_seq(hub, dataset):
    for _ in range(5):
        hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    page = hub.events_after(2, limit=2)
    assert [e["seq"] for e in page] == [3, 4]
    assert all(e["kind"] == "job.queued" for e in page)
    json.dumps(hub.events_after())
