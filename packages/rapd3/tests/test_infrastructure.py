"""What of rapd3 runs where (`GET /api/v1/infrastructure`)."""

import json
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from rapd3.bus import LocalBus
from rapd3.hub import Hub, open_store
from rapd3.hub.api import make_app
from rapd3.hub.infrastructure import SENDER_BEAT, Asked, Infrastructure, service, service_beat
from rapd3.runner.pipeline import NOT_NAMED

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
        "cannot": {"other": "no program", "long": NOT_NAMED},  # the second by choice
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


def test_a_program_says_what_machine_it_is_on():
    said = service_beat({}, uses=[{"part": "Redis", "hosts": ["127.0.0.1"]}])
    assert said["host"] and "." not in said["host"]
    assert said["system"].count(",") == 1
    assert said["address"] is None or not said["address"].startswith("127.")


def _machines(hub, bus, monkeypatch, **known):
    """The machines, where the name server and Redis know only these."""
    places = Infrastructure(hub, bus)
    places.names = Asked(lambda a: known["names"][a])
    places.addresses = Asked(lambda n: known["addresses"][n])
    monkeypatch.setattr(places, "_hub", lambda: HUB)
    monkeypatch.setattr(places, "_database", lambda: {"members": known["members"]})
    monkeypatch.setattr(places, "_messages", lambda: {"hosts": known["redis"]})
    return places.read()["machines"]


HUB = {"host": "hub-a", "address": "10.0.0.1", "system": "Rocky Linux 9.9, x86_64"}


def test_each_machine_is_listed_once_however_it_is_named(hub, monkeypatch):
    class Bus:
        address = None

        def systems(self):
            return {"10.0.0.2": "Linux 5.14.0-1.el9.x86_64 x86_64"}

        def get_key(self, key):
            return None

    hub.add_worker("w1")
    ready = {"host": "box", "address": "10.0.0.3", "system": "macOS 27.2, arm64"}
    hub.set_worker("w1", "idle", ready=ready)
    hub.add_worker("old")  # from before workers said more than their name
    hub.set_worker("old", "idle", ready={"host": "past"})
    got = _machines(
        hub,
        Bus(),
        monkeypatch,
        names={"10.0.0.2": "db-1"},
        addresses={"past": "10.0.0.4"},
        members=[{"address": f"10.0.0.{n}:27017"} for n in (1, 2, 3, 9)],
        redis=["10.0.0.2", "127.0.0.1", "10.0.0.1"],
    )
    assert [(m["name"], m["address"], m["system"]) for m in got] == [
        ("hub-a", "10.0.0.1", "Rocky Linux 9.9, x86_64"),
        ("past", "10.0.0.4", None),
        ("box", "10.0.0.3", "macOS 27.2, arm64"),
        ("db-1", "10.0.0.2", "Linux 5.14.0-1.el9, x86_64"),
        (None, "10.0.0.9", None),  # no name server knows it
    ]
    assert got[0]["known_as"] == ["hub-a", "10.0.0.1", "127.0.0.1"]
    assert got[2]["known_as"] == ["box", "10.0.0.3"]


def test_a_slow_answer_is_not_waited_for_twice():
    go, asked = threading.Event(), []

    def ask(key):
        asked.append(key)
        go.wait(10)
        return "a name"

    names = Asked(ask, wait_s=0.05)
    assert names.get("x") is None and names.get("x") is None and asked == ["x"]
    go.set()
    deadline = time.monotonic() + 5
    while names.get("x") is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert names.get("x") == "a name" and asked == ["x"]


def test_redis_says_what_its_servers_run_on(redis_server):
    from rapd3.bus.redis_bus import RedisBus

    bus = RedisBus(redis_server.url, prefix="rapd3:t:", retry_s=5)
    (system,) = bus.systems().values()
    assert " " in system
