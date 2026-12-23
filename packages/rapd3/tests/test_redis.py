"""What only the Redis back end has: users with access rules, made by an administrator
on every server; riding out a restart and a failover."""

import shlex
import uuid

import pytest
import redis as redis_py
from redis.exceptions import NoPermissionError

from rapd3.bus.redis_bus import (
    RedisBus,
    hub_rules,
    missing_users,
    new_worker_password,
    prepare_worker,
    remove_acl,
    secret_hash,
    worker_user,
)


def _admin(where, lines: list[str]) -> None:
    """Run commands as an administrator does in redis-cli: on every server."""
    if hasattr(where, "run_everywhere"):
        where.run_everywhere(lines)
        return
    client = redis_py.Redis(port=where.port, decode_responses=True)
    for line in lines:
        client.execute_command(*shlex.split(line))


def _add(where, hub: RedisBus, worker: str) -> tuple[str, str]:
    """A worker added as `rapd3 pool add-worker` does it, its user made by the admin."""
    password = new_worker_password()
    _admin(where, prepare_worker(hub, worker, secret_hash(password)))
    return worker_user(hub.prefix, worker), password


@pytest.fixture(params=["redis", "sentinel"])
def where(request):
    """One Redis server, or a master and two replicas behind Sentinel."""
    return request.getfixturevalue(
        "redis_server" if request.param == "redis" else "sentinel_cluster"
    )


@pytest.fixture
def hub_bus(where):
    return RedisBus(where.url, prefix=f"rapd3:t{uuid.uuid4().hex[:8]}:", retry_s=5)


def test_a_worker_reaches_its_own_streams_and_key_and_no_others(where, hub_bus):
    user, password = _add(where, hub_bus, "w1")
    assert user == hub_bus.prefix.replace(":", "-") + "worker-w1"
    _add(where, hub_bus, "w2")
    w1 = RedisBus(where.url, prefix=hub_bus.prefix, username=user, password=password, retry_s=5)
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

    renewed_user, renewed = _add(where, hub_bus, "w1")  # a new password ends the old
    assert renewed_user == user and renewed != password
    with pytest.raises(Exception, match="WRONGPASS|invalid"):
        RedisBus(
            where.url, prefix=hub_bus.prefix, username=user, password=password, retry_s=1
        ).get_key("hb:w1")
    _admin(where, remove_acl(hub_bus.prefix, "w1"))
    assert missing_users(hub_bus, ["w1"]) == {s: ["w1"] for s in missing_users(hub_bus, [])}


def test_the_hub_reads_users_but_cannot_make_them(where, hub_bus):
    name = f"rapd3-hub-{uuid.uuid4().hex[:6]}"
    _admin(where, [" ".join(["ACL SETUSER", name, "reset", *hub_rules(hub_bus.prefix), ">pw"])])
    hub = RedisBus(where.url, prefix=hub_bus.prefix, username=name, password="pw", retry_s=2)
    hub.add("events", "event.x", {}, sender="hub")
    prepare_worker(hub, "w1", secret_hash("x"))  # its consumer groups, which it may make
    assert all(lack == ["w1"] for lack in missing_users(hub, ["w1"]).values())
    for making in (("SETUSER", "x", "on"), ("DELUSER", name), ("SAVE",)):
        with pytest.raises(NoPermissionError):
            hub.redis.execute_command("ACL", *making)


def test_a_user_in_the_address_does_not_override_the_workers_own(where, hub_bus):
    user, password = _add(where, hub_bus, "w1")
    address = where.url.replace("://", "://rapd3-hub@")
    w1 = RedisBus(address, prefix=hub_bus.prefix, username=user, password=password, retry_s=5)
    assert "rapd3-hub" not in w1.url
    assert w1.redis.connection_pool.connection_kwargs["username"] == user
    name = f"w1-{uuid.uuid4().hex[:8]}"
    w1.redis.client_setname(name)  # the server says whose this connection is
    (client,) = [c for c in hub_bus.redis.client_list() if c["name"] == name]
    assert client["user"] == user


def test_a_senders_user_adds_signals_through_sentinel_and_nothing_else(sentinel_cluster):
    from rapd3.bus.redis_bus import knows_setinfo, sender_rules

    hub = RedisBus(sentinel_cluster.url, prefix=f"rapd3:t{uuid.uuid4().hex[:8]}:", retry_s=5)
    name = f"rapd3-sender-{uuid.uuid4().hex[:6]}"
    setinfo = knows_setinfo(hub.version())
    sentinel_cluster.run_everywhere(
        [
            " ".join(["ACL SETUSER", name, "reset", *sender_rules(hub.prefix, setinfo), ">pw"]),
            "ACL SAVE",
        ]
    )
    sender = RedisBus(sentinel_cluster.url, prefix=hub.prefix, username=name, password="pw")
    sender.add("signals", "signal.dataset", {"state": "complete"}, sender="sender:a")
    assert [m.body for m in hub.entries("signals")] == [{"state": "complete"}]
    for attempt in (lambda: sender.entries("signals"), lambda: sender.set_key("hb:w1", "x")):
        with pytest.raises(NoPermissionError):
            attempt()


def test_a_user_made_on_the_master_alone_is_found_missing_on_the_replicas(sentinel_cluster):
    hub = RedisBus(sentinel_cluster.url, prefix=f"rapd3:t{uuid.uuid4().hex[:8]}:", retry_s=5)
    servers = [f"{h}:{p}" for h, p in hub.servers()]
    assert len(servers) == 3 and servers[0] == f"127.0.0.1:{sentinel_cluster.master_port()}"
    lines = prepare_worker(hub, "w1", secret_hash("x"))
    hub.redis.execute_command(*shlex.split(lines[0]))  # on the master only: not replicated
    assert missing_users(hub, ["w1"]) == {servers[0]: [], servers[1]: ["w1"], servers[2]: ["w1"]}
    sentinel_cluster.run_everywhere(lines)
    assert missing_users(hub, ["w1"]) == dict.fromkeys(servers, [])


def test_operations_wait_while_redis_restarts_and_lose_nothing_unacknowledged(own_redis):
    import threading
    import time

    bus = RedisBus(own_redis.url, prefix="rapd3:t:", retry_s=20)
    first = bus.add("worker-events:w1", "job.finished", {"job_id": "a"}, sender="worker:w1")
    bus.read("hub", "hub", ["worker-events:w1"])  # delivered, not yet acknowledged
    threading.Thread(target=own_redis.restart, kwargs={"down_s": 1.0}).start()
    time.sleep(0.2)
    second = bus.add("worker-events:w1", "job.finished", {"job_id": "b"}, sender="worker:w1")
    assert [m.entry_id for m in bus.pending("hub", "worker-events:w1")] == [first]
    assert [m.entry_id for m in bus.read("hub", "hub", ["worker-events:w1"])] == [second]


def test_entries_delivered_in_an_answer_that_never_arrived_are_read_again(redis_server):
    """Redis gave the entries to the reader and marked them pending; the answer was
    lost with the connection. A later read of new entries would never give them."""

    class LosesAnAnswer(redis_py.Redis):
        lost = 0

        def xreadgroup(self, *args, **kwargs):
            found = super().xreadgroup(*args, **kwargs)
            if found and not self.lost:
                self.lost += 1
                raise redis_py.TimeoutError("Timeout reading from socket")
            return found

    client = LosesAnAnswer(port=redis_server.port, decode_responses=True)
    prefix = f"rapd3:t{uuid.uuid4().hex[:8]}:"
    bus = RedisBus(redis_server.url, prefix=prefix, client=client, retry_s=5)
    first = bus.add("signals", "signal.dataset", {"n": 1}, sender="sender:x")
    second = bus.add("signals", "signal.dataset", {"n": 2}, sender="sender:x")
    assert [m.entry_id for m in bus.read("hub", "hub", ["signals"])] == [first, second]
    assert client.lost == 1
    bus.ack("hub", "signals", first)
    bus.trim("signals", first)  # as the hub does: the second is still there to act on
    assert [m.entry_id for m in bus.pending("hub", "signals")] == [second]
    assert bus.read("hub", "hub", ["signals"]) == []  # and is not given a second time


def test_a_pending_entry_trimmed_away_is_acknowledged_when_read_again(redis_server):
    class FailsOnce(redis_py.Redis):
        failed = 0

        def xreadgroup(self, *args, **kwargs):
            if not self.failed:
                self.failed += 1
                raise redis_py.ConnectionError("Connection reset by peer")
            return super().xreadgroup(*args, **kwargs)

    prefix = f"rapd3:t{uuid.uuid4().hex[:8]}:"
    before = RedisBus(redis_server.url, prefix=prefix, retry_s=5)
    gone = before.add("signals", "signal.dataset", {"n": 1}, sender="sender:x")
    kept = before.add("signals", "signal.dataset", {"n": 2}, sender="sender:x")
    before.read("hub", "hub", ["signals"])  # both delivered, neither acknowledged
    before.trim("signals", gone)
    client = FailsOnce(port=redis_server.port, decode_responses=True)
    bus = RedisBus(redis_server.url, prefix=prefix, client=client, retry_s=5)
    assert [m.entry_id for m in bus.read("hub", "hub", ["signals"])] == [kept]
    assert before.redis.xpending(prefix + "signals", "hub")["pending"] == 1


def test_a_blocked_read_follows_the_master_when_the_old_one_stops_answering(own_cluster):
    """The master hangs without closing its connections, as a machine that froze or
    dropped off the network does. A read in flight must not go on trying it once the
    Sentinels name another: it used to, for as long as the retries lasted."""
    import os
    import signal
    import threading
    import time

    bus = RedisBus(own_cluster.url, prefix="rapd3:t:", retry_s=60)
    bus.read("hub", "hub", ["signals"])
    old = own_cluster.server_at(own_cluster.master_port())
    stop, got = threading.Event(), []

    def follow():
        while not stop.is_set():
            got.extend(bus.read("hub", "hub", ["signals"], block_s=0.5))

    reader = threading.Thread(target=follow, daemon=True)
    reader.start()
    time.sleep(1)
    os.kill(old.process.pid, signal.SIGSTOP)
    try:
        deadline = time.monotonic() + 60
        while True:  # until the Sentinels name another master
            time.sleep(0.5)
            assert time.monotonic() < deadline, "no failover in 60 s"
            try:
                if own_cluster.master_port() != old.port:
                    break
            except RuntimeError:
                continue
        writer = RedisBus(own_cluster.url, prefix="rapd3:t:", retry_s=30)
        sent = writer.add("signals", "signal.dataset", {"n": 1}, sender="sender:x")
        deadline = time.monotonic() + 30  # the socket timeout, and room to spare
        while not got:
            assert time.monotonic() < deadline, "the read is still on the old master"
            time.sleep(0.1)
        assert [m.entry_id for m in got] == [sent]
    finally:
        stop.set()
        os.kill(old.process.pid, signal.SIGCONT)
        reader.join(30)


def test_a_key_set_once_does_not_wait_for_a_redis_that_is_away(own_redis):
    import time

    bus = RedisBus(own_redis.url, prefix="rapd3:t:", retry_s=30)
    bus.set_key("outlet:hb", "{}", once=True)
    own_redis.stop()
    started = time.monotonic()
    with pytest.raises(redis_py.ConnectionError):
        bus.set_key("outlet:hb", "{}", once=True)
    assert time.monotonic() - started < 5
    own_redis.start()
    bus.set_key("outlet:hb", "{}", once=True)


def test_a_workers_user_saved_by_the_admin_outlives_a_restart(own_redis):
    hub = RedisBus(own_redis.url, prefix="rapd3:t:", retry_s=20)
    user, password = _add(own_redis, hub, "w1")
    own_redis.restart()  # kept in the ACL file by ACL SAVE
    assert missing_users(hub, ["w1"]) == {f"127.0.0.1:{own_redis.port}": []}
    w1 = RedisBus(own_redis.url, prefix="rapd3:t:", username=user, password=password, retry_s=5)
    w1.set_key("hb:w1", "idle", 15)
    assert hub.get_key("hb:w1") == "idle"


def test_the_hub_and_a_worker_follow_the_master_when_it_is_killed(own_cluster):
    import threading
    import time

    hub = RedisBus(own_cluster.url, prefix="rapd3:t:", retry_s=30)
    user, password = _add(own_cluster, hub, "w1")
    w1 = RedisBus(own_cluster.url, prefix="rapd3:t:", username=user, password=password, retry_s=30)
    first = w1.add("worker-events:w1", "job.finished", {"job_id": "a"}, sender="worker:w1")
    hub.read("hub", "hub", ["worker-events:w1"])  # delivered, not yet acknowledged
    assert hub.redis.wait(2, 2000) == 2  # on both replicas
    before, old = hub.run_id(), own_cluster.master_port()
    failed: list[BaseException] = []

    def fail_over():
        try:
            own_cluster.failover(down_s=1.0)
        except BaseException as error:
            failed.append(error)

    moving = threading.Thread(target=fail_over, daemon=True)
    moving.start()
    deadline = time.monotonic() + 30
    while own_cluster.server_at(old).process is not None:
        assert not failed, f"the failover failed before the master was down: {failed[0]!r}"
        assert time.monotonic() < deadline, "the master was not killed in 30 s"
        time.sleep(0.01)
    # Sent while there is no master: each waits for the new one.
    w1.set_key("hb:w1", "a:1", 15)
    second = w1.add("worker-events:w1", "job.finished", {"job_id": "b"}, sender="worker:w1")
    moving.join(60)
    assert not moving.is_alive(), "the failover did not finish in 60 s"
    assert not failed, f"the failover failed: {failed[0]!r}"
    assert hub.servers()[0] != ("127.0.0.1", old) and hub.run_id() != before
    assert [m.entry_id for m in hub.pending("hub", "worker-events:w1")] == [first]
    assert [m.entry_id for m in hub.read("hub", "hub", ["worker-events:w1"])] == [second]
    assert hub.get_key("hb:w1") == "a:1"
    with pytest.raises(NoPermissionError):  # the new master holds it to the same rules
        w1.set_key("hb:w2", "idle", 15)


def test_the_hub_and_a_worker_follow_the_master_when_sentinel_hands_it_over(own_cluster):
    # Writes made while Sentinel hands over may reach the old master after the new one
    # is promoted, and be lost when the old one becomes its replica: replication is
    # asynchronous. What is shown here is that both clients find the new master.
    hub = RedisBus(own_cluster.url, prefix="rapd3:t:", retry_s=30)
    user, password = _add(own_cluster, hub, "w1")
    w1 = RedisBus(own_cluster.url, prefix="rapd3:t:", username=user, password=password, retry_s=30)
    first = w1.add("worker-events:w1", "job.finished", {"job_id": "a"}, sender="worker:w1")
    hub.read("hub", "hub", ["worker-events:w1"])
    assert hub.redis.wait(2, 2000) == 2
    old = own_cluster.master_port()
    new = own_cluster.failover(kill=False)
    w1.set_key("hb:w1", "a:1", 15)  # on a connection to the old master, now a replica
    second = w1.add("worker-events:w1", "job.finished", {"job_id": "b"}, sender="worker:w1")
    assert hub.servers()[0] == ("127.0.0.1", new) != ("127.0.0.1", old)
    assert [m.entry_id for m in hub.pending("hub", "worker-events:w1")] == [first]
    assert [m.entry_id for m in hub.read("hub", "hub", ["worker-events:w1"])] == [second]
    assert hub.get_key("hb:w1") == "a:1"


def test_the_hub_warns_while_a_server_lacks_a_workers_user(sentinel_cluster, tmp_path, caplog):
    from rapd3.hub import Hub, open_store
    from rapd3.hub.command import UserCheck

    hub = Hub(open_store())
    bus = RedisBus(sentinel_cluster.url, prefix=f"rapd3:t{uuid.uuid4().hex[:8]}:", retry_s=5)
    hub.add_worker("w1")
    hub.set_bus_secret("w1", secret_hash("x"))
    hub.add_worker("local")  # the hub's own worker has no user of its own
    now = [0.0]
    check = UserCheck(bus, hub, every_s=60, repeat_s=3600, clock=lambda: now[0])
    lines = prepare_worker(bus, "w1", secret_hash("x"))
    bus.redis.execute_command(*shlex.split(lines[0]))  # the master alone
    with caplog.at_level("WARNING"):
        problems = check.check()
    assert sorted(problems.values()) == [["w1"], ["w1"]]
    assert caplog.text.count("does not know the users of these workers: w1;") == 2
    caplog.clear()
    now[0] = 61
    assert check.check() == problems and "does not know" not in caplog.text  # said once
    now[0] = 30
    assert check.check() is None  # not due
    sentinel_cluster.run_everywhere(lines)
    now[0] = 200
    with caplog.at_level("INFO"):
        assert check.check() == {}
    assert "every Redis server knows every worker's user" in caplog.text


def test_the_setup_an_administrator_runs_names_the_hubs_rules_for_every_server():
    from rapd3.bus.redis_bus import setup_text

    text = setup_text("necat-test")
    assert "CONFIG SET appendonly yes" in text
    assert "ACL SETUSER rapd3-hub reset " + " ".join(hub_rules("rapd3:necat-test:")) in text
    assert "~rapd3:necat-test:*" in text and "on every server" in text
    assert "acl|setuser" not in text


def test_client_setinfo_is_known_from_redis_7_2():
    from rapd3.bus.redis_bus import knows_setinfo

    assert not knows_setinfo("7.0.15") and not knows_setinfo("7.1.0")
    assert knows_setinfo("7.2.4") and knows_setinfo("8.2.1") and knows_setinfo("255.255.255")


def test_a_workers_user_may_name_its_client_only_where_redis_knows_how(where, hub_bus):
    from rapd3.bus.redis_bus import knows_setinfo

    user, _ = _add(where, hub_bus, "w1")
    commands = hub_bus.redis.acl_getuser(user)["commands"]
    assert ("+client|setinfo" in commands) == knows_setinfo(hub_bus.version())


def test_the_printed_worker_user_leaves_setinfo_out_if_any_server_is_older(
    sentinel_cluster, monkeypatch
):
    """One line for every server: a replica on Redis 7.0 among newer ones."""
    hub = RedisBus(sentinel_cluster.url, prefix=f"rapd3:t{uuid.uuid4().hex[:8]}:", retry_s=5)
    if "+client|setinfo" not in prepare_worker(hub, "w1", secret_hash("x"))[0]:
        pytest.skip("these servers are older than Redis 7.2 already")
    older = hub.servers()[-1]
    server = hub.server

    def as_if_older(host, port):
        client = server(host, port)
        if (host, port) == older:
            info = client.info
            client.info = lambda *a, **k: {**info(*a, **k), "redis_version": "7.0.15"}
        return client

    monkeypatch.setattr(hub, "server", as_if_older)
    assert "+client|setinfo" not in prepare_worker(hub, "w1", secret_hash("x"))[0]


def test_the_setup_gives_a_sender_both_forms_with_the_version_each_needs():
    from rapd3.bus.redis_bus import sender_rules, setup_text

    text = setup_text("necat-test", senders=["rapd3-sender"])
    newer = " ".join(sender_rules("rapd3:necat-test:", True))
    older = " ".join(sender_rules("rapd3:necat-test:", False))
    assert "+client|setinfo" in newer and "+client|setinfo" not in older
    assert f"\nACL SETUSER rapd3-sender reset {newer} >PASSWORD\n" in text
    assert f"\n# ACL SETUSER rapd3-sender reset {older} >PASSWORD\n" in text


def test_a_worker_without_the_setinfo_rule_still_connects(where, hub_bus):
    from rapd3.bus.redis_bus import worker_acl

    password = new_worker_password()
    prepare_worker(hub_bus, "w1", secret_hash(password))
    _admin(where, worker_acl(hub_bus.prefix, "w1", secret_hash(password), False))  # as on 7.0
    user = worker_user(hub_bus.prefix, "w1")
    assert "+client|setinfo" not in hub_bus.redis.acl_getuser(user)["commands"]
    w1 = RedisBus(where.url, prefix=hub_bus.prefix, username=user, password=password, retry_s=5)
    w1.set_key("hb:w1", "idle", 15)  # redis-py carries on when CLIENT SETINFO is refused
    assert hub_bus.get_key("hb:w1") == "idle"


# TLS: off at NE-CAT for now, and turned on by settings alone (decision 39, amended)


@pytest.mark.parametrize(
    "sentinel_tls, cert, option",
    [(True, "server", ""), (False, "server", ""), (True, "named", "check_hostname=no")],
    ids=["tls-everywhere", "tls-servers-plain-sentinels", "certificates-name-a-host-only"],
)
def test_tls_to_the_sentinels_and_the_servers_is_a_matter_of_settings(
    tmp_path, tls, new_cluster, sentinel_tls, cert, option
):
    """Servers serving TLS alone and asking clients for a certificate; the Sentinels
    on TLS too, or not; certificates naming the servers' addresses, or only a hostname,
    as when Sentinels give the master by IP address. Each is an address and files."""
    from rapd3.bus import open_bus

    cluster = new_cluster(tls=tls, sentinel_tls=sentinel_tls, cert=cert)
    url = cluster.url + (("&" if "?" in cluster.url else "?") + option if option else "")
    files = {"ca": str(tls.ca), "cert": str(tls.client), "key": str(tls.client_key)}
    hub = open_bus(local=tmp_path / "unused.db", redis=url, site="tls", **files)
    user, password = _add(cluster, hub, "w1")
    w1 = open_bus(
        local=tmp_path / "unused.db",
        redis=url,
        site="tls",
        username=user,
        password=password,
        **files,
    )
    first = w1.add("worker-events:w1", "job.finished", {"job_id": "a"}, sender="worker:w1")
    assert [m.entry_id for m in hub.read("hub", "hub", ["worker-events:w1"])] == [first]
    assert missing_users(hub, ["w1"]) == {f"127.0.0.1:{s.port}": [] for s in cluster.servers}
    cluster.failover(kill=True)  # and found again, over TLS
    w1.set_key("hb:w1", "idle", 15)
    assert hub.get_key("hb:w1") == "idle"

    def refused(**given):
        bus = RedisBus(url, prefix="rapd3:tls:", retry_s=1, **given)
        with pytest.raises(redis_py.ConnectionError):
            bus.get_key("hb:w1")

    refused(ca=files["ca"])  # no certificate of its own: the server asks for one
    refused(cert=files["cert"], key=files["key"])  # an authority it does not know
    if option:  # the certificate names a host, not the address it was reached at
        strict = RedisBus(cluster.url, prefix="rapd3:tls:", retry_s=1, **files)
        with pytest.raises(redis_py.ConnectionError):
            strict.get_key("hb:w1")
