"""What only the Redis back end has: users with access rules, and riding out a restart."""

import uuid

import pytest
from redis.exceptions import NoPermissionError

from rapd3.bus.redis_bus import RedisBus, remove_worker_user, set_worker_user, worker_user


@pytest.fixture
def hub_bus(redis_server):
    return RedisBus(redis_server.url, prefix=f"rapd3:t{uuid.uuid4().hex[:8]}:", retry_s=5)


def test_a_worker_reaches_its_own_streams_and_key_and_no_others(redis_server, hub_bus):
    user, password = set_worker_user(hub_bus, "w1")
    assert user == hub_bus.prefix.replace(":", "-") + "worker-w1"
    set_worker_user(hub_bus, "w2")
    w1 = RedisBus(
        redis_server.url, prefix=hub_bus.prefix, username=user, password=password, retry_s=5
    )
    hub_bus.add("jobs:w1", "job.offer", {"job_id": "a"}, sender="hub")
    hub_bus.add("jobs:w2", "job.offer", {"job_id": "b"}, sender="hub")
    (offer,) = w1.read("w1", "w1", ["jobs:w1"])
    assert offer.body == {"job_id": "a"} and [m.entry_id for m in w1.pending("w1", "jobs:w1")]
    w1.ack("w1", "jobs:w1", offer.entry_id)
    w1.add("worker-events:w1", "job.claimed", {"job_id": "a"}, sender="worker:w1")
    w1.set_key("hb:w1", "a:1", 15)
    assert hub_bus.get_key("hb:w1") == "a:1"
    w1.read("w1", "w1", ["control:w1"])
    w1.delete_key("hb:w1")  # as it stops
    assert hub_bus.get_key("hb:w1") is None

    refused = [
        lambda: w1.read("w2", "w2", ["jobs:w2"]),  # another worker's offers
        lambda: w1.read("w1", "w1", ["jobs:w2"]),
        lambda: w1.add("worker-events:w2", "job.finished", {}, sender="worker:w2"),  # forging
        lambda: w1.set_key("hb:w2", "idle", 15),
        lambda: w1.delete_key("hb:w2"),
        lambda: w1.delete_key("jobs:w1"),  # it deletes only its heartbeat
        lambda: w1.add("events", "event.job.queued", {}, sender="hub"),
        lambda: w1.entries("signals"),
        lambda: w1.trim("jobs:w1", offer.entry_id),  # trimming is the hub's
        lambda: w1.redis.keys("*"),
        lambda: w1.redis.execute_command("ACL", "SETUSER", "x", "on"),
    ]
    for attempt in refused:
        with pytest.raises(NoPermissionError):
            attempt()

    renewed_user, renewed = set_worker_user(hub_bus, "w1")  # a new password ends the old
    assert renewed_user == user and renewed != password
    with pytest.raises(Exception, match="WRONGPASS|invalid"):
        RedisBus(
            redis_server.url, prefix=hub_bus.prefix, username=user, password=password, retry_s=1
        ).get_key("hb:w1")
    remove_worker_user(hub_bus, "w1")
    assert worker_user(hub_bus.prefix, "w1") not in hub_bus.redis.acl_users()


def test_operations_wait_while_redis_restarts_and_lose_nothing_unacknowledged(own_redis):
    import threading

    bus = RedisBus(own_redis.url, prefix="rapd3:t:", retry_s=20)
    first = bus.add("worker-events:w1", "job.finished", {"job_id": "a"}, sender="worker:w1")
    bus.read("hub", "hub", ["worker-events:w1"])  # delivered, not yet acknowledged
    threading.Thread(target=own_redis.restart, kwargs={"down_s": 1.0}).start()
    import time

    time.sleep(0.2)
    second = bus.add("worker-events:w1", "job.finished", {"job_id": "b"}, sender="worker:w1")
    assert [m.entry_id for m in bus.pending("hub", "worker-events:w1")] == [first]
    assert [m.entry_id for m in bus.read("hub", "hub", ["worker-events:w1"])] == [second]


def test_a_user_in_the_address_does_not_override_the_workers_own(redis_server, hub_bus):
    user, password = set_worker_user(hub_bus, "w1")
    address = redis_server.url.replace("redis://", "redis://rapd3-hub@")
    w1 = RedisBus(address, prefix=hub_bus.prefix, username=user, password=password, retry_s=5)
    assert "rapd3-hub" not in w1.url
    assert w1.redis.connection_pool.connection_kwargs["username"] == user
    name = f"w1-{uuid.uuid4().hex[:8]}"
    w1.redis.client_setname(name)  # the server says whose this connection is
    (client,) = [c for c in hub_bus.redis.client_list() if c["name"] == name]
    assert client["user"] == user


def test_a_workers_user_forgotten_in_a_restart_is_made_again_from_its_hash(own_redis):
    from rapd3.bus.redis_bus import missing_users, secret_hash

    hub = RedisBus(own_redis.url, prefix="rapd3:t:", retry_s=20)
    user, password = set_worker_user(hub, "w1")
    assert missing_users(hub, {"w1": secret_hash(password)}) == []
    own_redis.restart()  # users made with ACL SETUSER live in memory only
    assert hub.redis.acl_getuser(user) is None
    assert missing_users(hub, {"w1": secret_hash(password)}) == ["w1"]
    w1 = RedisBus(own_redis.url, prefix="rapd3:t:", username=user, password=password, retry_s=5)
    w1.set_key("hb:w1", "idle", 15)  # the same password works again
    assert hub.get_key("hb:w1") == "idle"
    with pytest.raises(NoPermissionError):
        w1.set_key("hb:w2", "idle", 15)  # and the same rules


def test_the_setup_an_administrator_runs_names_the_hubs_rules():
    from rapd3.bus.redis_bus import hub_rules, setup_text

    text = setup_text("necat-test")
    assert "CONFIG SET appendonly yes" in text
    assert "ACL SETUSER rapd3-hub reset " + " ".join(hub_rules("rapd3:necat-test:")) in text
    assert "~rapd3:necat-test:*" in text


def test_client_setinfo_is_known_from_redis_7_2():
    from rapd3.bus.redis_bus import knows_setinfo

    assert not knows_setinfo("7.0.15") and not knows_setinfo("7.1.0")
    assert knows_setinfo("7.2.4") and knows_setinfo("8.2.1") and knows_setinfo("255.255.255")


def test_a_workers_user_may_name_its_client_only_where_redis_knows_how(hub_bus):
    from rapd3.bus.redis_bus import knows_setinfo

    user, _ = set_worker_user(hub_bus, "w1")
    commands = hub_bus.redis.acl_getuser(user)["commands"]
    assert ("+client|setinfo" in commands) == knows_setinfo(hub_bus.version())


def test_the_setup_gives_a_sender_both_forms_with_the_version_each_needs():
    from rapd3.bus.redis_bus import sender_rules, setup_text

    text = setup_text("necat-test", senders=["rapd3-sender"])
    newer = " ".join(sender_rules("rapd3:necat-test:", True))
    older = " ".join(sender_rules("rapd3:necat-test:", False))
    assert "+client|setinfo" in newer and "+client|setinfo" not in older
    assert f"\nACL SETUSER rapd3-sender reset {newer} >PASSWORD\n" in text
    assert f"\n# ACL SETUSER rapd3-sender reset {older} >PASSWORD\n" in text


def test_a_worker_without_the_setinfo_rule_still_connects(redis_server, hub_bus, monkeypatch):
    monkeypatch.setattr(hub_bus, "version", lambda: "7.0.15")  # as on Redis 7.0
    user, password = set_worker_user(hub_bus, "w1")
    assert "+client|setinfo" not in hub_bus.redis.acl_getuser(user)["commands"]
    w1 = RedisBus(
        redis_server.url, prefix=hub_bus.prefix, username=user, password=password, retry_s=5
    )
    w1.set_key("hb:w1", "idle", 15)  # redis-py carries on when CLIENT SETINFO is refused
    assert hub_bus.get_key("hb:w1") == "idle"
