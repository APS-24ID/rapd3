"""The outlet (ADR 0016): rapd3's record followed by change stream on a one-node replica
set, written as records of its own; and a line on each dataset, sent on a Redis stream
(ADR 0019)."""

import json
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jsonschema
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pymongo import MongoClient
from referencing import Registry, Resource

from rapd3.bus import LocalBus
from rapd3.bus.redis_bus import RedisBus
from rapd3.cli import build_parser
from rapd3.hub import Hub, open_store
from rapd3.hub.api import make_app
from rapd3.outlet import BEAT, KINDS, STREAM, SUMMARY, Outlet
from rapd3.outlet.command import main_outlet
from rapd3.outlet.health import reading
from rapd3.outlet.records import dataset_summary_record, summary_record
from rapd3.runner.job import run_job

PERSON = {"kind": "person", "id": "u1"}
SCHEMAS = Path(__file__).parents[1] / "src" / "rapd3" / "outlet" / "schemas"
SCHEMA_OF = {
    "dataset": "dataset-1",
    "job": "job-1",
    "result_summary": "result-summary-1",
    "dataset_summary": "dataset-summary-1",
}


def _schemas() -> tuple[dict, Registry]:
    found = {
        p.name.removesuffix(".schema.json"): json.loads(p.read_text())
        for p in SCHEMAS.glob("*.json")
    }
    registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in found.values()
    )
    return found, registry


def _plain(value):
    """A record as a reader sees it in JSON: object ids as their hex strings."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def check(kind: str, record: dict) -> None:
    """The record is valid by its published schema, with exactly the fields it names."""
    schemas, registry = _schemas()
    schema = schemas[SCHEMA_OF[kind]]
    jsonschema.Draft202012Validator(
        schema, registry=registry, format_checker=jsonschema.FormatChecker()
    ).validate(_plain(record))
    assert set(record) == set(schema["properties"])


@pytest.fixture
def hub(stub):
    def find(name):
        if name != "stub-reduce":
            raise LookupError(f"no pipeline {name!r}")
        return stub

    return Hub(open_store(), pipelines=find)


@pytest.fixture
def bus(redis_server):
    return RedisBus(redis_server.url, prefix=f"rapd3:t{uuid.uuid4().hex[:8]}:", retry_s=5)


@pytest.fixture
def client(mongod):
    with MongoClient(mongod.url, tz_aware=False) as made:
        yield made


@pytest.fixture
def make_outlet(hub, bus, client):
    def make(**options):
        return Outlet(client, hub.store.name, f"{hub.store.name}_outlet", bus, **options)

    return make


class Running:
    """An outlet following in a thread, until stopped."""

    def __init__(self, outlet: Outlet):
        self.outlet = outlet
        self.stop = threading.Event()
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 10
        while outlet.state() is None:  # its change stream is open
            assert time.monotonic() < deadline, "the outlet did not start"
            time.sleep(0.02)

    def _run(self):
        try:
            self.outlet.run(self.stop)
        except BaseException as error:  # noqa: BLE001 - kept for the test to see
            self.error = error

    def halt(self):
        self.stop.set()
        self.thread.join(10)
        assert self.error is None, self.error


@pytest.fixture
def running(make_outlet):
    started = []

    def start(**options) -> Running:
        started.append(Running(make_outlet(**options)))
        return started[-1]

    yield start
    for one in started:
        one.stop.set()
        one.thread.join(10)


def wait_for(test, what: str, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while True:
        found = test()
        if found:
            return found
        assert time.monotonic() < deadline, f"no {what} after {timeout} s"
        time.sleep(0.05)


def records(outlet: Outlet, kind: str) -> list[dict]:
    return list(outlet.records(kind).find().sort("seq", 1))


def sent_summaries(bus) -> list[dict]:
    found = []
    for message in bus.entries(STREAM):
        assert message.type == SUMMARY and message.msg_id == f"outlet-{message.body['seq']}"
        found.append(message.body)
    return found


def signal(state, **extra):
    body = {
        "state": state,
        "kind": "run",
        "storage": "beamline-data",
        "files": ["group/20261222/lysozyme_1_master.h5"],
        "sender_ref": "r1",
        "beamline": "X",
        "source_ids": {"collector": "record-17"},
        "series_unique_id": "01SERIES",
        "session_id": "s-42",
        "group_name": "smithlab",
        "run_number": 1,
        "puck": "P7",
        "sample_position": 3,
        "expected_frames": 5,
    }
    return body | extra


def run_reduce(hub, job, nxmx, workdir, worker="w1"):
    if hub.job(job.id).state == "queued":
        hub.start_job(job.id, worker)
    offer = {
        "job_id": job.id,
        "requester": job.requester,
        "settings": job.settings,
        "dataset": {"dataset_id": job.dataset_id, "master": str(nxmx), "first": 1, "last": 5},
    }
    done = run_job(
        hub.find_pipeline(job.pipeline), offer, workdir, storage="local", worker_id=worker
    )
    files = {p.name: p for p in workdir.iterdir()}
    return hub.finish_job(
        job.id, job.attempt, worker, done.outcome, document=done.document, files=files
    )


def all_sent(outlet: Outlet, bus) -> bool:
    state = outlet.state()
    return state["summary_seq"] > 0 and state["sent"] == state["summary_seq"]


def add_dataset(hub, name: str = "a") -> str:
    dataset, _ = hub.add_dataset(storage="local", key=f"/data/{name}.h5", first=1, last=5)
    return dataset.id


def queue(hub, dataset_id: str | None = None):
    where = dataset_id or add_dataset(hub)
    return hub.queue_job(pipeline="stub-reduce", requester=PERSON, dataset_id=where)


# Records appearing


def test_a_dataset_its_job_and_its_result_appear_as_records_and_a_summary(
    hub, bus, running, nxmx, tmp_path
):
    one = running()
    outlet = one.outlet

    def shown_as(state):  # changes close together make one summary, so wait for each
        wait_for(lambda: [r["state"] for r in records(outlet, "dataset_summary")] == [state], state)

    hub.receive_signal(signal("started"), sender="sender:X")
    dataset_id = hub.store.db.datasets.find_one()["_id"]
    shown_as("collecting")
    hub.receive_signal(signal("complete", frames_written=5), sender="sender:X")
    shown_as("complete")
    job = hub.queue_job(pipeline="stub-reduce", requester=PERSON, dataset_id=str(dataset_id))
    shown_as("queued")
    hub.start_job(job.id, "w1")
    shown_as("running")
    workdir = tmp_path / "work"
    done = run_reduce(hub, job, nxmx, workdir)
    assert done.state == "succeeded"
    wait_for(lambda: records(outlet, "result_summary"), "result summary")
    wait_for(lambda: all_sent(outlet, bus), "every summary")
    one.halt()

    (ds,) = records(outlet, "dataset")
    check("dataset", ds)
    assert ds["_id"] == dataset_id and ds["state"] == "complete"
    assert (ds["session_id"], ds["group"], ds["beamline"]) == ("s-42", "smithlab", "X")
    assert (ds["source"], ds["source_dataset_id"]) == ("X:collector", "record-17")
    assert (ds["storage"], ds["key"]) == ("beamline-data", "group/20261222/lysozyme_1_master.h5")
    assert (ds["puck"], ds["sample_position"], ds["frames_written"]) == ("P7", 3, 5)

    (jb,) = records(outlet, "job")
    check("job", jb)
    assert jb["_id"] == ObjectId(job.id) and jb["state"] == "succeeded"
    assert (jb["session_id"], jb["group"], jb["pipeline"]) == ("s-42", "smithlab", "stub-reduce")
    assert jb["outcome"]["result_id"] == ObjectId(done.result_id)

    (summary,) = records(outlet, "result_summary")
    check("result_summary", summary)
    assert summary["_id"] == ObjectId(done.result_id) and summary["summary"] == "reduce/1"
    figures = summary["figures"]
    assert figures["space_group"] == {"number": 19, "symbol": "P 21 21 21"}
    assert figures["cell"]["a"] == 40 and figures["d_high"] == 1.8 and figures["d_low"] == 40.0
    assert figures["outer"]["cc_half"] == 0.998 and figures["outer"]["completeness"] == 99.5
    assert figures["mosaicity"]["definition"] == "mxi.sigma_m"

    # One summary, changed in place, and sent whole each time it changed.
    (line,) = records(outlet, "dataset_summary")
    check("dataset_summary", line)
    sent = sent_summaries(bus)
    for said in sent:
        check("dataset_summary", said)
    assert [x["seq"] for x in sent] == list(range(1, len(sent) + 1))
    assert sent[-1] == _plain(line) and line["_id"] == dataset_id
    assert [x["state"] for x in sent] == [
        "collecting",
        "complete",
        "queued",
        "running",
        "succeeded",  # the result and the job's end are one change of the summary
    ]
    assert [x["pipeline"] for x in sent] == [None, None] + ["stub-reduce"] * 3
    assert line["result_id"] == ObjectId(done.result_id)
    shown = line["show"]
    assert (shown["summary"], shown["space_group"]) == ("reduce/1", "P 21 21 21")
    assert shown["cell"] == [40, 50, 60, 90, 90, 90] and shown["d_high"] == 1.8
    assert (line["results"], line["processing"], line["fit"]) == (1, False, None)
    assert [x["processing"] for x in sent] == [False, False, True, True, False]
    # The detector's series id, by which remote knows the data, is on every one.
    assert {r["series_unique_id"] for k in KINDS for r in records(outlet, k)} == {"01SERIES"}
    assert {(x["series_unique_id"], x["session_id"], x["group"]) for x in sent} == {
        ("01SERIES", "s-42", "smithlab")
    }


def test_a_negative_job_carries_its_message_and_figures_reached(hub, running, nxmx, tmp_path, bus):
    one = running()
    dataset, _ = hub.add_dataset(storage="local", key=str(nxmx), first=1, last=5)
    job = hub.queue_job(
        pipeline="stub-reduce",
        requester=PERSON,
        dataset_id=dataset.id,
        settings={"mode": "negative"},
    )
    workdir = tmp_path / "work"
    assert run_reduce(hub, job, nxmx, workdir).state == "negative"
    outlet = one.outlet
    (summary,) = wait_for(lambda: records(outlet, "result_summary"), "result summary")
    wait_for(lambda: (records(outlet, "job") or [{}])[0].get("state") == "negative", "negative job")
    one.halt()
    check("result_summary", summary)
    assert summary["outcome"] == "negative"
    assert summary["negative"] == {"reason": "could_not_index", "message": "No lattice."}
    assert summary["figures"]["space_group"] is None
    (jb,) = records(outlet, "job")
    check("job", jb)
    assert jb["outcome"]["message"] == "No lattice."
    (line,) = records(outlet, "dataset_summary")
    check("dataset_summary", line)
    assert (line["state"], line["show"]) == ("negative", {"message": "No lattice."})
    assert line["result_id"] == summary["_id"] and line["results"] == 1
    # No signal: the dataset's beamline identifiers are null, and still valid.
    (ds,) = records(outlet, "dataset")
    check("dataset", ds)
    assert ds["session_id"] is None and ds["group"] is None and ds["series_unique_id"] is None


# The summary: which of a dataset's jobs and results it shows


CELL = ("a", "b", "c", "alpha", "beta", "gamma")


def cell(*values) -> dict:
    return {k: {"value": v, "su": None} for k, v in zip(CELL, values, strict=True)}


class History:
    """A dataset's jobs and results as rapd3's documents, in the order they are made."""

    def __init__(self, kind: str = "run", state: str = "complete"):
        self.dataset = {"_id": ObjectId(), "kind": kind, "state": state, "meta": {}}
        self.jobs: list[dict] = []
        self.results: list[dict] = []

    def _at(self) -> str:
        n = len(self.jobs) + len(self.results)
        return f"2026-12-22T12:{n:02}:00.000+00:00"

    def job(self, state: str, question: str = "reduce", **extra) -> dict:
        job = {"_id": ObjectId(), "question": question, "pipeline": f"p-{question}"}
        self.jobs.append(job | {"state": state, "queued_at": self._at()} | extra)
        return self.jobs[-1]

    def result(self, job: dict, summary: dict, outcome: str = "succeeded") -> dict:
        question = job["question"]
        result = {
            "_id": ObjectId(),
            "job_id": job["_id"],
            "dataset_id": self.dataset["_id"],
            "created": self._at(),
            "question": question,
            "outcome": outcome,
            "document": {"summary_version": f"{question}/1", "summary": summary},
        }
        self.results.append(result)
        job |= {"state": outcome, "result_id": result["_id"]}
        return result

    def reduced(self, d_high: float) -> dict:
        return self.result(self.job("running"), {"resolution": {"d_high": d_high}})

    def fitted(self, reduction: dict, r_free: float, **job) -> dict:
        inputs = [{"as": "mtz", "kind": "result", "job_id": str(reduction["job_id"])}]
        r = {"before": 0.5, "after": r_free}
        return self.result(
            self.job("running", "fit-ligand", inputs=inputs, **job),
            {"refinement": {"r_work": r, "r_free": r}},
        )

    def summary(self) -> dict:
        line = dataset_summary_record(self.dataset, self.jobs, self.results)
        check("dataset_summary", line | {"seq": 1, "written": "2026-12-22T12:59:00.000+00:00"})
        return line


def test_the_summary_is_the_dataset_then_its_job_until_there_is_a_success():
    h = History(state="collecting")
    line = h.summary()
    assert (line["state"], line["show"], line["processing"]) == ("collecting", None, False)
    job = h.job("queued")
    assert (h.summary()["state"], h.summary()["show"], h.summary()["processing"]) == (
        "queued",
        None,
        True,
    )
    job |= {"state": "running"}
    assert h.summary()["show"] is None  # no step has finished
    job |= {"step": "index"}
    assert h.summary()["show"] == {"after": "index"}
    job |= {"state": "failed", "reason": "mxi crashed"}
    line = h.summary()
    assert (line["state"], line["show"]) == ("failed", {"message": "mxi crashed"})
    assert (line["results"], line["result_id"], line["processing"]) == (0, None, False)


def test_the_newest_success_stays_until_a_newer_one_replaces_it():
    h = History()
    first = h.reduced(1.8)
    again = h.job("running", step="index")
    line = h.summary()
    assert (line["result_id"], line["state"]) == (first["_id"], "succeeded")
    assert line["show"]["d_high"] == 1.8 and line["processing"] and line["results"] == 1
    negative = {"reason": "could_not_index", "message": "No lattice."}
    h.result(again, {"negative": negative}, "negative")
    line = h.summary()  # a reprocess that gives nothing hides nothing, but is counted
    assert line["result_id"] == first["_id"] and line["show"]["d_high"] == 1.8
    assert (line["results"], line["processing"]) == (2, False)
    second = h.reduced(1.6)
    line = h.summary()
    assert (line["result_id"], line["show"]["d_high"]) == (second["_id"], 1.6)
    assert line["results"] == 3


def test_integrations_run_for_comparison_do_not_replace_the_standard_answer():
    h = History()
    rule = {"requester": {"kind": "rule", "id": "a-rule@1.0"}}
    standard = h.result(h.job("running", standard=True, **rule), {"resolution": {"d_high": 1.8}})
    beside = h.job("running", standard=False, **rule)
    line = h.summary()
    assert line["result_id"] == standard["_id"] and not line["processing"]
    h.result(beside, {"resolution": {"d_high": 1.5}})
    line = h.summary()
    assert (line["result_id"], line["results"]) == (standard["_id"], 2)
    person = h.job("running", requester={"kind": "person", "id": "u1"})
    again = h.result(person, {"resolution": {"d_high": 1.7}})
    assert h.summary()["result_id"] == again["_id"]

    only = History()  # where the standard job gave nothing, another's success is shown
    only.job("failed", standard=True, reason="crashed", **rule)
    other = only.reduced(1.9)
    only.jobs[-1] |= {"standard": False} | rule
    assert only.summary()["result_id"] == other["_id"]


def test_a_runs_summary_gives_the_fraction_of_spots_indexed():
    h = History()
    h.result(h.job("running"), {"processing": {"fraction_indexed": 0.98765}})
    assert h.summary()["show"]["indexed"] == 0.988


def test_a_result_that_another_supersedes_is_neither_shown_nor_counted():
    h = History()
    wrong = h.reduced(1.47)
    assert h.summary()["state"] == "succeeded"
    assert h.summary()["show"]["indexed"] is None  # not given by this one
    negative = {"reason": "no_signal", "message": "No measurable signal."}
    right = h.result(h.job("running"), {"negative": negative}, "negative")
    assert h.summary()["result_id"] == wrong["_id"]  # only a later negative one
    right["document"]["supersedes"] = str(wrong["_id"])
    line = h.summary()
    assert (line["state"], line["result_id"]) == ("negative", right["_id"])
    assert line["show"] == {"message": "No measurable signal."} and line["results"] == 1


def test_a_ligand_fit_adds_its_r_values_to_the_reduction_it_was_made_from():
    h = History()
    first = h.reduced(1.8)
    assert h.summary()["fit"] is None
    h.fitted(first, 0.22049)
    line = h.summary()
    assert line["result_id"] == first["_id"] and line["pipeline"] == "p-reduce"
    assert line["fit"] == {"r_work": 0.22, "r_free": 0.22}
    assert line["results"] == 1  # the fit is on the summary, not one more result
    h.fitted(first, 0.24, pipeline="dimple-refine")
    h.fitted(first, 0.19, pipeline="sherd-place")
    assert h.summary()["fit"]["r_free"] == 0.24  # DIMPLE's, though sherd's is newer
    found = {"requester": {"kind": "rule", "id": "fit-found-structure@1.0"}}
    h.fitted(first, 0.48, pipeline="sherd-place", **found)
    assert h.summary()["fit"]["r_free"] == 0.24  # a model rapd3 found stands only if better
    h.fitted(first, 0.2, pipeline="sherd-place", **found)
    assert h.summary()["fit"]["r_free"] == 0.2
    second = h.reduced(1.6)
    assert h.summary()["fit"] is None  # not made from the reduction now shown
    h.fitted(second, 0.21)
    assert h.summary()["fit"]["r_free"] == 0.21


def test_a_snapshots_summary_is_its_lattice():
    h = History("snapshot")
    images = [
        {"image": 1, "omega": 290.0, "width": 1.0, "spots": 1030, "indexed": 1028},
        {"image": 2, "omega": 380.0, "width": 1.0, "spots": 923, "indexed": None},
    ]
    result = h.result(
        h.job("running", "characterise"),
        {
            "images": images,
            "lattice": {
                "cell": cell(57.7039, 57.6643, 149.8001, 89.88, 89.96, 90.03),
                "lattice": {"lattice": "tP", "cell": cell(57.684, 57.684, 149.8, 90, 90, 90)},
                "indexed_fraction": 0.99812,
            },
            "resolution_estimate": {"d": 1.984, "method": "spot extent"},
            "angles_from": "signal",
        },
    )
    assert h.summary()["show"] == {
        "summary": "characterise/1",
        "lattice": "tP",
        "cell": [57.68, 57.68, 149.8, 90, 90, 90],
        "indexed": 0.998,
        "d_estimate": 1.98,
        "strategy": None,
    }
    record = summary_record(result, {"pipeline": "mxi-characterise"}, None)
    check("result_summary", record | {"seq": 1, "written": "2026-12-22T12:00:01.000+00:00"})
    assert record["figures"]["images"] == images and record["figures"]["cell"]["a"] == 57.684


def test_a_snapshot_with_no_diffraction_shows_its_message():
    h = History("snapshot")
    negative = {"reason": "no_diffraction", "message": "No spots."}
    h.result(h.job("running", "characterise"), {"images": [], "negative": negative}, "negative")
    assert (h.summary()["state"], h.summary()["show"]) == ("negative", {"message": "No spots."})


# Job progress, updated in place


def test_a_jobs_progress_is_updated_in_place_with_a_new_sequence_each_step(hub, running, bus):
    one = running()
    outlet = one.outlet
    job = queue(hub)

    def job_record(**want):
        def test():
            found = records(outlet, "job")
            if found and all(found[0].get(k) == v for k, v in want.items()):
                return found[0]

        return wait_for(test, f"job record with {want}")

    queued = job_record(state="queued")
    assert queued["progress"] is None
    hub.start_job(job.id, "w1")
    started = job_record(state="running")
    hub.record_step(job.id, 1, "w1", "index", "started")
    index = wait_for(lambda: (r := records(outlet, "job")) and r[0]["progress"] and r[0], "a step")
    hub.record_step(job.id, 1, "w1", "index", "finished")  # the same step: no new record
    hub.record_step(job.id, 1, "w1", "scale", "started")
    scale = wait_for(
        lambda: (
            (r := records(outlet, "job"))
            and (r[0]["progress"] or {}).get("step") == "scale"
            and r[0]
        ),
        "the next step",
    )
    wait_for(lambda: all_sent(outlet, bus), "every summary")
    one.halt()

    check("job", scale)
    assert outlet.target.jobs.count_documents({}) == 1  # one record, changed in place
    assert queued["seq"] < started["seq"] < index["seq"] < scale["seq"]
    assert index["progress"]["step"] == "index"
    assert scale["progress"]["changed"] >= index["progress"]["changed"]
    shown = [x["show"] for x in sent_summaries(bus) if x["state"] == "running"]
    assert shown == [None, {"after": "index"}, {"after": "scale"}]


# Restarting


def test_a_restart_resumes_where_it_left_off_and_sends_what_it_had_not(
    hub, make_outlet, running, bus, monkeypatch
):
    first = running()
    a = queue(hub)
    wait_for(lambda: all_sent(first.outlet, bus), "the first summary")

    # A crash between committing a record and sending its summary.
    sends = []
    original = Outlet.send

    def lost(self, said):
        if said:
            sends.append(said)
            raise ConnectionError("the outlet stopped before sending")
        return original(self, said)

    monkeypatch.setattr(Outlet, "send", lost)
    hub.start_job(a.id, "w1")
    wait_for(lambda: sends, "a summary that never went")
    first.stop.set()
    first.thread.join(10)
    assert isinstance(first.error, ConnectionError)
    monkeypatch.setattr(Outlet, "send", original)
    state = first.outlet.state()
    assert state["summary_seq"] > state["sent"]  # written, never sent

    # While no outlet runs, rapd3 goes on.
    b = queue(hub, add_dataset(hub, "b"))
    hub.start_job(b.id, "w2")

    second = running()
    outlet = second.outlet
    wait_for(
        lambda: (
            {str(r["_id"]) for r in records(outlet, "job") if r["state"] == "running"}
            == {a.id, b.id}
        ),
        "both jobs running",
    )
    wait_for(lambda: all_sent(outlet, bus), "every summary")
    second.halt()

    sent = sent_summaries(bus)
    seqs = [n["seq"] for n in sent]
    assert seqs == sorted(seqs)
    # Every sequence given went out at least once: none lost.
    assert set(seqs) == set(range(1, outlet.state()["summary_seq"] + 1))
    assert outlet.state()["since"] == state["since"]  # still writing from its first start


def test_a_restart_with_nothing_new_sends_nothing_again(hub, running, bus):
    first = running()
    queue(hub)
    wait_for(lambda: all_sent(first.outlet, bus), "the summary")
    first.halt()
    count = len(sent_summaries(bus))
    second = running()
    time.sleep(1)
    second.halt()
    assert len(sent_summaries(bus)) == count


# Summaries Redis took and then lost


def _sent_seqs(bus) -> list[int]:
    return [n["seq"] for n in sent_summaries(bus)]


def _newest(outlet) -> set[int]:
    """The sequence of each dataset's summary as the outlet now holds it."""
    return {r["seq"] for r in records(outlet, "dataset_summary")}


def _follow_until(outlet, stream, test) -> None:
    deadline = time.monotonic() + 10
    while not test():
        assert time.monotonic() < deadline
        change = stream.try_next()
        if change is not None:
            outlet.handle(change)


def test_summaries_the_old_master_took_and_the_new_one_lacks_are_sent_again(
    hub, client, own_cluster
):
    """A master that is replaced drops what it had not passed on, though it said it
    had each summary. Here Sentinel hands the master over, and two summaries, one from
    the middle and the newest, are removed from the new master as if never passed on."""
    bus = RedisBus(own_cluster.url, prefix="rapd3:t:", retry_s=30)
    outlet = Outlet(client, hub.store.name, f"{hub.store.name}_outlet", bus, beat_s=0.1)
    one = Running(outlet)
    try:
        for name in "abcd":
            queue(hub, add_dataset(hub, name))
        wait_for(lambda: all_sent(outlet, bus), "every summary")
        time.sleep(0.5)  # each looked for, and found
        assert bus.redis.wait(2, 2000) == 2
        entry = {m.body["seq"]: m.entry_id for m in bus.entries(STREAM)}
        newest = sorted(_newest(outlet))  # each dataset's summary as it now stands
        lost = [entry[newest[1]], entry[newest[-1]]]
        new = own_cluster.server_at(own_cluster.failover(kill=False)).client()
        assert new.xdel(bus.prefix + STREAM, *lost) == 2
        queue(hub, add_dataset(hub, "e"))  # the outlet goes on meanwhile
        wait_for(
            lambda: all_sent(outlet, bus) and _newest(outlet) <= set(_sent_seqs(bus)),
            "the lost summaries and the new one",
            timeout=30,
        )
        time.sleep(1)
        assert len(_sent_seqs(bus)) == len(set(_sent_seqs(bus)))  # once: none sent for ever
    finally:
        one.stop.set()
        one.thread.join(10)


def test_summaries_the_streams_cap_trimmed_away_are_not_taken_for_lost(hub, running, bus):
    one = running(beat_s=0.05, stream_max=1)
    for i in range(150):
        queue(hub, add_dataset(hub, str(i)))
    wait_for(lambda: all_sent(one.outlet, bus), "every summary")
    bus.redis.failures += 1  # as a lost connection leaves it: every entry is looked for
    time.sleep(1)
    one.halt()
    kept = [n["seq"] for n in sent_summaries(bus)]
    assert len(kept) < 150 and kept == sorted(set(kept))  # trimmed, and none sent again


def test_a_summary_gone_from_one_redis_is_sent_again_after_a_lost_connection(hub, running, bus):
    one = running(beat_s=0.1)
    for name in "abc":
        queue(hub, add_dataset(hub, name))
    wait_for(lambda: all_sent(one.outlet, bus), "every summary")
    time.sleep(0.3)
    seqs = _sent_seqs(bus)
    entry = {m.body["seq"]: m.entry_id for m in bus.entries(STREAM)}
    lost = sorted(_newest(one.outlet))[1]
    assert bus.redis.xdel(bus.prefix + STREAM, entry[lost]) == 1
    bus.redis.failures += 1  # as a lost connection leaves it: every entry is looked for
    wait_for(lambda: lost in _sent_seqs(bus), "the lost summary")
    one.halt()
    assert sorted(_sent_seqs(bus)) == seqs


def test_a_loss_the_first_look_could_not_see_is_found_once_the_change_has_settled(
    hub, make_outlet, bus, monkeypatch
):
    """The first look may reach the old master, which still holds everything."""
    monkeypatch.setattr("rapd3.outlet.outlet.SETTLE_S", 0.2)
    one = make_outlet()
    one.prepare()
    with one.open() as stream:
        queue(hub)
        _follow_until(one, stream, lambda: one.state()["summary_seq"] and all_sent(one, bus))
        one.resend_lost()
        bus.redis.failures += 1
        assert one.resend_lost() == 0  # all still there
        newest = max(_sent_seqs(bus))
        entry = {m.body["seq"]: m.entry_id for m in bus.entries(STREAM)}
        assert bus.redis.xdel(bus.prefix + STREAM, entry[newest]) == 1
        assert one.resend_lost() == 0  # not looked for yet
        time.sleep(0.25)
        assert [one.resend_lost(), one.resend_lost()] == [1, 0]
        assert max(_sent_seqs(bus)) == newest


def test_a_restart_sends_again_from_where_the_stream_ends(hub, make_outlet, bus):
    """An outlet that starts remembers nothing of where its summaries went: it goes by
    the stream's newest entry, and sends again no more than the stream keeps."""
    first = make_outlet(stream_max=2)
    first.prepare()
    with first.open() as stream:
        for name in "abcd":
            queue(hub, add_dataset(hub, name))
        _follow_until(
            first, stream, lambda: first.state()["summary_seq"] == 4 and all_sent(first, bus)
        )
    last = first.state()["sent"]
    with make_outlet(stream_max=2).open():
        pass
    assert [n["seq"] for n in sent_summaries(bus)][-1] == last  # nothing lost: nothing sent
    count = len(sent_summaries(bus))
    bus.redis.delete(bus.prefix + STREAM)
    with make_outlet(stream_max=2).open():
        pass
    assert [n["seq"] for n in sent_summaries(bus)] == [last - 1, last] and count >= 2
    assert first.state()["sent"] == last


def test_an_outlet_that_may_not_read_its_stream_goes_on_without_looking(
    hub, make_outlet, bus, caplog
):
    from redis.exceptions import NoPermissionError

    class WriteOnly:
        asked = 0

        def __init__(self, bus):
            self.bus = bus

        def entries_from(self, stream, first):
            WriteOnly.asked += 1
            raise NoPermissionError("this user has no permissions to run 'xrange'")

        def __getattr__(self, name):
            return getattr(self.bus, name)

    outlet = make_outlet()
    outlet.bus = WriteOnly(bus)
    outlet.prepare()
    with outlet.open() as stream:
        for n, name in enumerate("ab", start=1):
            add_dataset(hub, name)
            _follow_until(outlet, stream, lambda n=n: outlet.state()["sent"] == n)
            assert outlet.beat(force=True)["sent"] == n
    assert WriteOnly.asked == 1 and "may not read the stream" in caplog.text
    assert _sent_seqs(bus) == [1, 2]


# Writing twice


def test_a_change_handled_twice_writes_nothing_and_sends_nothing(hub, make_outlet, bus):
    outlet = make_outlet()
    outlet.prepare()
    dataset_id = add_dataset(hub)
    with outlet.open() as stream:
        job = queue(hub, dataset_id)
        change = wait_for(stream.try_next, "the change")
        first = outlet.handle(change)
        record = records(outlet, "job")[0]
        again = outlet.handle(change)
    assert len(first) == 1 and again == []
    assert records(outlet, "job") == [record]  # same seq, same written
    assert str(record["_id"]) == job.id
    assert sent_summaries(bus) == first and first[0]["seq"] == 1


def test_a_summary_sent_twice_is_the_same_summary(hub, running, make_outlet, bus):
    dataset_id = add_dataset(hub)
    one = running()
    queue(hub, dataset_id)
    wait_for(lambda: all_sent(one.outlet, bus), "the summary")
    one.halt()
    outlet = make_outlet()
    outlet.target["outlet"].update_one({"_id": "state"}, {"$set": {"sent": 0}})
    again = outlet.announce()
    first, second = sent_summaries(bus)
    assert first == second == again[0]


# Another database for the dataset summaries


def test_dataset_summaries_can_be_kept_in_their_readers_database(hub, running, bus, client):
    reader = f"{hub.store.name}_reader"
    client[reader].sessions.insert_one({"_id": "theirs"})
    dataset_id = add_dataset(hub)
    one = running(summaries=reader)
    queue(hub, dataset_id)
    wait_for(lambda: all_sent(one.outlet, bus), "the summary")
    one.halt()
    (line,) = client[reader].rapd3_summaries.find()
    assert str(line["_id"]) == dataset_id and sent_summaries(bus)[-1] == _plain(line)
    # Only that collection is there, beside what the reader has; the rest stays the outlet's.
    assert set(client[reader].list_collection_names()) == {"sessions", "rapd3_summaries"}
    held = one.outlet.target.list_collection_names()
    assert "rapd3_summaries" not in held and {"jobs", "outlet"} <= set(held)
    client.drop_database(reader)


# The stream's cap


def test_the_stream_keeps_about_its_cap(redis_server, tmp_path):
    redis_bus = RedisBus(redis_server.url, prefix=f"rapd3:t{uuid.uuid4().hex[:8]}:", retry_s=5)
    local = LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")
    for i in range(1000):
        redis_bus.add(STREAM, SUMMARY, {"seq": i}, sender="outlet", maxlen=10)
    for i in range(30):
        local.add(STREAM, SUMMARY, {"seq": i}, sender="outlet", maxlen=10)
        local.add("other", "x", {}, sender="t")
    assert len(redis_bus.entries(STREAM)) < 200  # Redis trims about, a node at a time
    kept = [m.body["seq"] for m in local.entries(STREAM)]
    assert kept == list(range(20, 30)) and len(local.entries("other")) == 30


def test_the_outlet_caps_its_stream(hub, running, bus, redis_server):
    one = running(stream_max=1)
    for _ in range(150):
        hub.note("test.note")  # not watched
    for i in range(120):
        queue(hub, add_dataset(hub, str(i)))
    queued = {"state": "queued"}
    kept = one.outlet.records("dataset_summary")
    wait_for(lambda: kept.count_documents(queued) == 120, "all of them")
    wait_for(lambda: all_sent(one.outlet, bus), "every summary")
    one.halt()
    assert len(sent_summaries(bus)) < 120


# The heartbeat


def test_the_heartbeat_says_how_far_behind_and_what_was_sent(hub, running, bus):
    dataset_id = add_dataset(hub)
    one = running(beat_s=0.1)
    queue(hub, dataset_id)
    wait_for(lambda: all_sent(one.outlet, bus), "the summary")
    beat = wait_for(
        lambda: (b := json.loads(bus.get_key(BEAT) or "{}")).get("sent") == 1 and b,
        "a heartbeat after the summary",
    )
    one.halt()
    assert beat["seq"] == beat["sent"] == 1 and beat["behind_s"] < 60
    assert beat["since"] == one.outlet.state()["since"]
    assert reading(json.dumps(beat))["ok"]


def test_the_heartbeat_is_set_in_the_hubs_message_layer_too(hub, running, bus, tmp_path):
    theirs = LocalBus(tmp_path / "hub.db", prefix="rapd3:t:")
    dataset_id = add_dataset(hub)
    one = running(beat_s=0.1, hub_bus=theirs)
    queue(hub, dataset_id)
    wait_for(lambda: json.loads(theirs.get_key(BEAT) or "{}").get("sent") == 1, "the heartbeat")
    one.halt()
    beat = json.loads(theirs.get_key(BEAT))
    assert beat["host"] and beat["details"]["summaries in"].endswith(".rapd3_summaries")
    assert beat["details"]["sent"] == "1 summaries" and theirs.entries(STREAM) == []


def test_a_hub_whose_message_layer_is_away_is_asked_once_and_left_alone(hub, running, bus):
    class Away:
        asked: list = []

        def set_key(self, key, value, ttl_s=None, **options):
            self.asked.append(options)
            raise ConnectionError("the hub's Redis is away")

    one = running(beat_s=0.05, hub_bus=Away())
    queue(hub)
    wait_for(lambda: all_sent(one.outlet, bus), "the summary")
    time.sleep(0.5)  # ten heartbeats' time
    one.halt()
    assert Away.asked == [{"once": True}]  # not waited for, and not asked again yet


def test_the_health_read_shows_the_outlet_and_warns():
    at = datetime(2026, 12, 22, 12, tzinfo=UTC)
    beat = {"at": at.isoformat(), "behind_s": 0.2, "seq": 9, "sent": 9, "since": "x"}
    assert reading(None) is None  # no outlet switched on
    fresh = reading(json.dumps(beat), at + timedelta(seconds=5))
    assert fresh["ok"] and fresh["warning"] is None and fresh["age_s"] == 5
    silent = reading(json.dumps(beat), at + timedelta(minutes=5))
    assert not silent["ok"] and silent["warning"].startswith("silent")
    behind = reading(json.dumps(beat | {"behind_s": 900}), at + timedelta(seconds=5))
    assert not behind["ok"] and "behind" in behind["warning"]


def test_the_hubs_health_carries_the_outlets_heartbeat(hub):
    beat = {"at": datetime.now(UTC).isoformat(), "behind_s": 1.5, "seq": 3, "sent": 3}
    app = make_app(hub, site=None, outlet_beat=lambda: json.dumps(beat))
    health = TestClient(app).get("/api/v1/health").json()
    assert health["ok"] and health["outlet"]["ok"] and health["outlet"]["behind_s"] == 1.5
    none = TestClient(make_app(hub, site=None)).get("/api/v1/health").json()
    assert none["outlet"] is None


# The command


def test_rapd3_outlet_runs_until_stopped(hub, redis_server, tmp_path, mongo_database):
    site = f"t{uuid.uuid4().hex[:8]}"
    args = build_parser().parse_args(
        [
            "outlet",
            "--data",
            str(tmp_path / "data"),
            "--redis",
            redis_server.url,
            "--site",
            site,
            "--outlet-database",
            f"{mongo_database}_outlet",
            "--no-log-file",
        ]
    )
    stop = threading.Event()
    done = []
    thread = threading.Thread(target=lambda: done.append(main_outlet(args, stop)), daemon=True)
    thread.start()
    bus = RedisBus(redis_server.url, prefix=f"rapd3:{site}:", retry_s=5)
    beat = wait_for(lambda: bus.get_key(BEAT), "a heartbeat")
    queue(hub)
    wait_for(lambda: sent_summaries(bus), "a summary")
    stop.set()
    thread.join(15)
    assert done == [0] and json.loads(beat)["since"]


def test_the_outlet_refuses_rapd3s_own_database(tmp_path, mongo_database):
    args = build_parser().parse_args(
        ["outlet", "--data", str(tmp_path), "--outlet-database", mongo_database, "--no-log-file"]
    )
    assert main_outlet(args, threading.Event()) == 2
    args.outlet_database, args.summaries_database = "other", mongo_database
    assert main_outlet(args, threading.Event()) == 2
