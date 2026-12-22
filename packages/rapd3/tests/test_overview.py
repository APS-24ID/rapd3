"""The reads the website's status, datasets and jobs pages start from."""

import pytest
from fastapi.testclient import TestClient

from rapd3.hub import Hub, open_store
from rapd3.hub.api import make_app

RULE = {"kind": "rule", "id": "r@1.0"}
SENDER = "sender:X"


class Ticking:
    """The hub's clock, set by the test."""

    now = "2026-12-14T12:00:00.000+00:00"

    def __call__(self):
        return self.now


def signal(state, ref="r1", **extra):
    return {
        "state": state,
        "kind": "run",
        "storage": "beamline-data",
        "files": [f"group/{ref}_master.h5"],
        "sender_ref": ref,
        "beamline": "X",
        "source_ids": {"collector": ref},
    } | extra


@pytest.fixture
def hub(stubs):
    clock = Ticking()
    hub = Hub(open_store(), pipelines=lambda n: stubs[n], clock=clock)
    hub.clock_set = clock
    return hub


@pytest.fixture
def get(hub):
    client = TestClient(make_app(hub, site=None))
    return lambda path, **params: (
        client.get(f"/api/v1/{path}", params=params).raise_for_status().json()
    )


def at(hub, time):
    hub.clock_set.now = f"2026-12-14T{time}:00.000+00:00"


def collected(hub, ref, beamline="X", **extra):
    hub.receive_signal(signal("complete", ref, beamline=beamline, **extra), sender=SENDER)
    return next(d for d in hub.datasets() if d.source_dataset_id == ref)


def queued(hub, dataset, **more):
    return hub.queue_job(
        pipeline="stub-reduce", dataset_id=dataset.id, requester=RULE, **({"standard": True} | more)
    )


def failed(hub, dataset, reason="broke"):
    job = queued(hub, dataset)
    hub.start_job(job.id, "w1")
    hub.finish_job(job.id, 1, "w1", "failed", reason=reason)
    return job


def test_a_page_of_datasets_comes_with_its_processing(hub, get):
    first = collected(hub, "r1", run_number=1)
    at(hub, "12:01")
    second = collected(hub, "r2", beamline="Y")
    job = failed(hub, second)
    page = get("processing", limit=1)
    (row,) = page["datasets"]
    assert row["dataset"]["dataset_id"] == second.id and row["dataset"]["beamline"] == "Y"
    assert [j["job_id"] for j in row["jobs"]] == [job.id] and row["jobs"][0]["result"] is None
    assert page["next"] == second.id
    (row,) = get("processing", limit=5, before=second.id)["datasets"]
    assert row["dataset"]["dataset_id"] == first.id and row["jobs"] == []
    assert row["dataset"]["run_number"] == 1
    assert [r["dataset"]["beamline"] for r in get("processing", beamline="X")["datasets"]] == ["X"]


def test_status_has_each_beamline_with_what_is_coming(hub, get):
    assert get("status")["beamlines"] == []
    collected(hub, "r1", beamline="Y")
    hub.receive_signal(signal("anticipated", "r2", expected_frames=1800), sender=SENDER)
    hub.add_dataset(storage="local", key="/by-hand.h5")
    hub.add_worker("w1")
    got = get("status")
    assert [b["beamline"] for b in got["beamlines"]] == ["X", "Y", None]
    x, y, by_hand = got["beamlines"]
    assert x["datasets"] == [] and x["coming"][0]["images"] == 1800
    assert len(y["datasets"]) == 1 and y["coming"] == []
    assert by_hand["datasets"][0]["dataset"]["locations"][0]["key"] == "/by-hand.h5"
    assert got["workers"] == {"idle": 0, "busy": 0, "offline": 1}
    assert got["waiting"] == 0 and got["oldest_waiting"] is None


def test_a_failed_job_needs_attention_until_it_is_run_again(hub, get):
    dataset = collected(hub, "r1")
    job = failed(hub, dataset, reason="no space left")
    (place,) = get("status")["attention"]["jobs"]
    assert place["job"]["job_id"] == job.id and place["job"]["reason"] == "no space left"
    assert place["dataset"]["dataset_id"] == dataset.id
    at(hub, "12:05")
    again = queued(hub, dataset)
    assert get("status")["attention"]["jobs"] == []
    hub.cancel_job(again.id, "not needed", by="u1")  # cancelled is no answer
    assert [p["job"]["job_id"] for p in get("status")["attention"]["jobs"]] == [job.id]
    hub.clock_set.now = "2026-12-15T12:01:00.000+00:00"  # a day later
    assert get("status")["attention"]["jobs"] == []


def test_a_job_no_worker_can_take_and_a_refused_signal_need_attention(hub, get):
    busy, stuck = queued(hub, collected(hub, "r1")), queued(hub, collected(hub, "r2"))
    hub.set_waiting(busy.id, {"why": "busy", "message": "all are busy", "workers": {}})
    hub.set_waiting(stuck.id, {"why": "none_can", "message": "no worker has it", "workers": {}})
    hub.receive_signal(signal("complete", kind=None), sender=SENDER)
    got = get("status")
    assert [p["job"]["job_id"] for p in got["attention"]["jobs"]] == [stuck.id]
    (refused,) = got["attention"]["refused"]
    assert (refused["sender"], refused["reason"]) == (SENDER, "no kind")
    assert got["waiting"] == 2 and got["oldest_waiting"] == busy.queued_at


def test_the_queue_is_in_the_order_it_is_given_out(hub, get):
    dataset = collected(hub, "r1")
    plain = queued(hub, dataset)
    after = queued(hub, dataset, waits_for=plain.id, priority=9)
    at(hub, "12:01")
    urgent = queued(hub, dataset, priority=5)
    got = get("queue")
    order = [p["job"]["job_id"] for p in got["waiting"]]
    assert order == [urgent.id, plain.id, after.id] and got["n_waiting"] == 3
    assert order[:2] == [j.id for j in hub.ready_jobs()]
    hub.start_job(urgent.id, "w1")
    hub.cancel_job(after.id, "not needed", by="u1")
    broke = failed(hub, collected(hub, "r2"))
    got = get("queue")
    assert [p["job"]["job_id"] for p in got["running"]] == [urgent.id]
    assert {p["job"]["job_id"] for p in got["ended"]} == {after.id, broke.id}
    assert got["running"][0]["dataset"]["dataset_id"] == dataset.id
