"""What of rapd3 runs where (`GET /api/v1/infrastructure`)."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from rapd3.bus import LocalBus
from rapd3.hub import Hub, open_store
from rapd3.hub.api import make_app
from rapd3.hub.infrastructure import SENDER_BEAT, Infrastructure, service, service_beat

NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)
PERSON = {"kind": "person", "id": "u1"}


@pytest.fixture
def hub(stub):
    return Hub(open_store(), pipelines=lambda n: {"stub-reduce": stub}[n])


@pytest.fixture
def bus(tmp_path):
    return LocalBus(tmp_path / "bus.db", prefix="rapd3:t:")


def read(hub, bus, **options) -> dict:
    app = make_app(hub, site=None, infrastructure=Infrastructure(hub, bus, **options))
    return TestClient(app).get("/api/v1/infrastructure").raise_for_status().json()


def test_the_hub_says_where_it_and_its_database_run(hub, bus, tmp_path):
    got = read(hub, bus, site="x", folder=tmp_path, rules=["reduce-when-complete"])
    assert got["hub"]["host"] and got["hub"]["pid"] and got["hub"]["site"] == "x"
    assert got["hub"]["disk"]["total"] >= got["hub"]["disk"]["free"] > 0
    assert got["hub"]["rules"] == ["reduce-when-complete"]
    database = got["database"]
    assert (database["state"], database["name"]) == ("up", hub.store.name)
    assert [m["role"] for m in database["members"]] == ["primary"] and database["set"]
    assert got["messages"]["kind"] == "local file"


def test_workers_and_jobs_are_shown(hub, bus):
    hub.add_worker("w1")
    ready = {
        "host": "studio",
        "takes": ["stub-reduce"],
        "cannot": {"other": "no program"},
        "has": {"cores": 8, "gpu": True, "programs": {"mxi": {"version": "1.3.6", "path": "/x"}}},
        "storage": {"data": "/data"},
        "rank": 2,
    }
    hub.set_worker("w1", "idle", ready=ready)
    dataset, _ = hub.add_dataset(storage="local", key="/a.h5", first=1, last=5)
    job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
    hub.start_job(job.id, "w1")
    hub.set_worker("w1", "busy", job_id=job.id)
    got = read(hub, bus)
    (worker,) = got["workers"]
    assert (worker["host"], worker["state"], worker["gpu"]) == ("studio", "busy", True)
    assert worker["programs"] == {"mxi": "1.3.6"} and worker["cannot"] == {"other": "no program"}
    assert worker["job"]["job_id"] == job.id and worker["job"]["dataset_id"] == dataset.id
    assert (got["queue"]["queued"], got["queue"]["running"]) == (1, 1)
    hub.finish_job(job.id, 1, "w1", "failed", step="x", reason="broke")
    assert read(hub, bus)["queue"]["failed"] == 1


def test_a_service_is_shown_as_its_heartbeat_says(hub, bus):
    unknown = {s["name"]: s["state"] for s in read(hub, bus)["services"]}
    assert unknown == {"sender": "unknown", "outlet": "unknown"}
    bus.set_key(SENDER_BEAT, json.dumps(service_beat({"follows": "x:collections"})))
    sender = read(hub, bus)["services"][0]
    assert sender["state"] == "up" and sender["host"] and sender["age_s"] < 60
    assert sender["details"] == {"follows": "x:collections"}


@pytest.mark.parametrize(
    ("age_s", "more", "state", "message"),
    [
        (5, {}, "up", None),
        (61, {}, "silent", "its heartbeat has stopped"),
        (5, {"behind_s": 301}, "warning", "301 s behind rapd3"),
        (5, {"problem": "cannot reach X"}, "warning", "cannot reach X"),
        (5, {"behind_s": 2, "problem": None}, "up", None),
    ],
)
def test_a_services_state(age_s, more, state, message):
    at = (NOW - timedelta(seconds=age_s)).isoformat()
    got = service("outlet", json.dumps({"at": at, "host": "h"} | more), NOW)
    assert (got["state"], got["message"]) == (state, message)


def test_an_unreadable_heartbeat_is_said_to_be():
    assert service("sender", "{", NOW)["state"] == "warning"


def test_what_cannot_be_reached_is_said_without_the_address(hub):
    class Gone:
        address = None

        def get_key(self, key):
            raise ConnectionError("redis://user:secret@host")

    got = read(hub, Gone())
    assert got["services"][0]["message"] == "ConnectionError"
    assert "secret" not in json.dumps(got)


def test_a_redis_address_is_given_without_its_user(hub, redis_server):
    from rapd3.bus.redis_bus import RedisBus

    bus = RedisBus(redis_server.url, prefix="rapd3:t:", retry_s=5)
    got = read(hub, bus)["messages"]
    assert got["state"] == "up" and got["version"] and "@" not in got["address"]
