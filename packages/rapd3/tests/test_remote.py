"""A worker on another machine: joining with a one-time token, over HTTPS and Redis
with TLS, and what the hub's workers' address serves (decision 36, as amended)."""

import hashlib
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from rapd3.hub import FINAL, Hub, NotFound, open_store
from rapd3.hub.api import make_app, make_worker_app
from rapd3.hub.client import HubClient, HubError

STUB_RUN = [sys.executable, str(Path(__file__).with_name("stub_run.py"))]
PERSON = {"kind": "person", "id": "u1"}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def tls(tmp_path_factory):
    """A certificate authority of the tests' own, and a certificate for this machine."""
    if shutil.which("openssl") is None:
        pytest.skip("openssl is not installed")
    d = tmp_path_factory.mktemp("tls")

    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=d, check=True, capture_output=True)

    # Extensions a strict check asks for (Python 3.13 sets VERIFY_X509_STRICT): the
    # authority's key usage, and the key identifiers that link the two.
    (d / "ca.cnf").write_text(
        "[req]\ndistinguished_name = dn\nprompt = no\n[dn]\nCN = rapd3 test CA\n"
        "[ca]\nbasicConstraints = critical, CA:TRUE\n"
        "keyUsage = critical, keyCertSign, cRLSign\nsubjectKeyIdentifier = hash\n"
    )
    openssl(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        "ca.key",
        "-out",
        "ca.pem",
        "-days",
        "2",
        "-config",
        "ca.cnf",
        "-extensions",
        "ca",
    )
    openssl(
        "req",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        "server.key",
        "-out",
        "server.csr",
        "-subj",
        "/CN=localhost",
    )
    (d / "server.ext").write_text(
        "basicConstraints = CA:FALSE\n"
        "keyUsage = critical, digitalSignature, keyEncipherment\n"
        "extendedKeyUsage = serverAuth\n"
        "subjectAltName = DNS:localhost, IP:127.0.0.1\n"
        "subjectKeyIdentifier = hash\nauthorityKeyIdentifier = keyid, issuer\n"
    )
    openssl(
        "x509",
        "-req",
        "-in",
        "server.csr",
        "-CA",
        "ca.pem",
        "-CAkey",
        "ca.key",
        "-CAcreateserial",
        "-out",
        "server.pem",
        "-days",
        "2",
        "-extfile",
        "server.ext",
    )
    return SimpleNamespace(ca=d / "ca.pem", cert=d / "server.pem", key=d / "server.key")


def _touch(path: Path) -> Path:
    path.touch()
    return path


@pytest.fixture
def tls_redis(tmp_path, tls):
    """A Redis serving TLS only."""
    import redis

    if shutil.which("redis-server") is None:
        pytest.skip("redis-server is not installed")
    port = _free_port()
    process = subprocess.Popen(
        [
            "redis-server",
            "--port",
            "0",
            "--tls-port",
            str(port),
            "--bind",
            "127.0.0.1",
            "--tls-cert-file",
            str(tls.cert),
            "--tls-key-file",
            str(tls.key),
            "--tls-ca-cert-file",
            str(tls.ca),
            "--tls-auth-clients",
            "no",
            "--appendonly",
            "yes",
            "--save",
            "",
            "--dir",
            str(tmp_path),
            "--aclfile",
            str(_touch(tmp_path / "users.acl")),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"rediss://localhost:{port}/0"
    client = redis.Redis.from_url(url, ssl_ca_certs=str(tls.ca))
    for _ in range(200):
        try:
            client.ping()
            break
        except redis.ConnectionError:
            if process.poll() is not None:
                pytest.skip("this redis-server does not serve TLS")
            time.sleep(0.02)
    yield url
    process.terminate()
    process.wait()


# The join token


def test_a_join_token_works_once_and_not_after_it_expires(tmp_path):
    hub = Hub(open_store(tmp_path / "s.db"))
    token, expires = hub.issue_join("far")
    assert hub.worker("far").state == "offline" and expires > "2026"
    assert hub.redeem_join(token) == "far"
    with pytest.raises(NotFound, match="used"):
        hub.redeem_join(token)
    old, _ = hub.issue_join("far", ttl_s=-1)
    with pytest.raises(NotFound, match="expired"):
        hub.redeem_join(old)
    with pytest.raises(NotFound):
        hub.redeem_join(old)  # spent even so
    gone, _ = hub.issue_join("far")
    hub.remove_worker("far")
    with pytest.raises(NotFound):
        hub.redeem_join(gone)


def test_a_join_token_is_never_taken_for_an_option(tmp_path):
    # Typed after --join on the worker's machine: a token starting with "-" would be
    # read as an option, so it is hex.
    from rapd3.cli import build_parser

    hub = Hub(open_store(tmp_path / "s.db"))
    for _ in range(50):
        token, _ = hub.issue_join("far")
        assert len(token) == 64 and int(token, 16) >= 0
        assert (
            build_parser()
            .parse_args(["worker", "start", "far", "--hub", "https://h:8731", "--join", token])
            .join
            == token
        )


def test_the_workers_address_serves_nothing_but_joining_and_a_jobs_files(tmp_path):
    from rapd3.hub.command import _serve_http

    hub = Hub(open_store(tmp_path / "s.db"))
    hub.add_worker("w1")
    port = _free_port()
    _serve_http(make_worker_app(hub, storages={"results": tmp_path}), port)
    outside = httpx.Client(base_url=f"http://127.0.0.1:{port}")
    for method, path in [
        ("GET", "/jobs"),
        ("GET", "/jobs/6b1f80000000000000000001"),
        ("POST", "/jobs"),
        ("GET", "/results/6b1f80000000000000000001"),
        ("GET", "/events"),
        ("GET", "/ledger"),
        ("GET", "/pool/workers"),
        ("POST", "/pool/workers/evil"),
        ("POST", "/pool/workers/w1/join"),
        ("PUT", "/projects/6b1f80000000000000000002/files/x.cif"),
        ("GET", "/openapi.json"),
        ("GET", "/docs"),
    ]:
        assert outside.request(method, path).status_code in (404, 405), (method, path)
    assert outside.get("/health").json()["ok"] is True
    assert outside.post("/join", json={"token": "x" * 40}).status_code == 403
    no_token = outside.get("/jobs/6b1f80000000000000000001/inputs/model")
    assert no_token.status_code == 401
    assert hub.workers()[0].name == "w1"  # nothing was added


# A whole run


def test_a_worker_joins_over_https_and_runs_a_job_through_redis_with_tls(
    tmp_path, tls, tls_redis, stubs, nxmx, monkeypatch
):
    from rapd3 import bus as bus_module
    from rapd3.bus.redis_bus import RedisBus
    from rapd3.cli import build_parser
    from rapd3.hub.command import (
        _forget_worker,
        _prepare_worker,
        _serve_http,
        _worker_bus,
        connect_worker,
    )
    from rapd3.hub.dispatch import Dispatcher

    monkeypatch.setattr(bus_module, "CREDENTIALS", tmp_path / "config")
    hub = Hub(open_store(tmp_path / "store.db"), pipelines=lambda n: stubs[n])
    bus = RedisBus(tls_redis, prefix="rapd3:t:", ca=str(tls.ca), retry_s=10)
    started = SimpleNamespace(redis=tls_redis, redis_for_workers=None, site="t")
    options = {
        "storages": {"results": tmp_path / "results"},
        "files_root": tmp_path / "files",
        "worker_bus": _worker_bus(bus, started, hub),
        "prepare_worker": _prepare_worker(bus, hub),
        "forget_worker": _forget_worker(bus),
    }
    local_port, workers_port = _free_port(), _free_port()
    _serve_http(make_app(hub, **options), local_port)
    _serve_http(make_worker_app(hub, **options), workers_port, "127.0.0.1", (tls.cert, tls.key))
    stop = threading.Event()
    dispatcher = Dispatcher(
        hub, bus, storages=options["storages"], files_root=options["files_root"]
    )
    threading.Thread(
        target=dispatcher.serve, args=(stop,), kwargs={"block_s": 0.05}, daemon=True
    ).start()

    given = HubClient(f"http://127.0.0.1:{local_port}").join_token("far")
    token = given["token"]
    # The hub makes no users: an administrator runs what it printed, on every server.
    assert given["redis"]["servers"] == [f"localhost:{tls_redis.rsplit(':', 1)[1].split('/')[0]}"]
    assert given["redis"]["commands"][-1] == "ACL SAVE"
    _admin(tls_redis, tls, given["redis"]["commands"])
    address = f"https://localhost:{workers_port}"
    with pytest.raises(httpx.ConnectError):  # the hub's certificate is checked
        HubClient(address).join(token)
    argv = [
        "worker",
        "start",
        "far",
        "--hub",
        address,
        "--ca",
        str(tls.ca),
        "--upload",
        "--data",
        str(tmp_path / "far"),
    ]
    worker = connect_worker(build_parser().parse_args([*argv, "--join", token]))
    kept = tmp_path / "config" / "worker-far.json"
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    with pytest.raises(HubError, match="403"):
        HubClient(address, ca=tls.ca).join(token)  # used

    worker.command, worker.find = STUB_RUN, lambda n: stubs[n]
    worker.available = lambda: sorted(stubs)
    threading.Thread(target=worker.serve, args=(stop,), daemon=True).start()
    try:
        dataset, _ = hub.add_dataset(storage="local", key=str(nxmx), first=1, last=5)
        job = hub.queue_job(pipeline="stub-reduce", dataset_id=dataset.id, requester=PERSON)
        deadline = time.monotonic() + 30
        while hub.job(job.id).state not in FINAL:
            assert time.monotonic() < deadline, hub.job(job.id)
            time.sleep(0.05)
        done = hub.job(job.id)
        assert (done.state, done.worker) == ("succeeded", "far"), done.reason
        files = hub.result(done.result_id)["files"]
        assert {f["where"]["kind"] for f in files} == {"hub"}  # uploaded over HTTPS
        assert bus.redis.acl_getuser(bus_module.redis_bus.worker_user("rapd3:t:", "far"))
    finally:
        stop.set()
        time.sleep(0.6)

    again = connect_worker(build_parser().parse_args(argv))  # from what it kept
    assert again.bus.get_key("hb:far") in (None, "idle")
    removed = HubClient(f"http://127.0.0.1:{local_port}").remove_worker("far")
    user = bus_module.redis_bus.worker_user("rapd3:t:", "far")
    assert removed["redis"]["commands"] == [f"ACL DELUSER {user}", "ACL SAVE"]
    _admin(tls_redis, tls, removed["redis"]["commands"])
    assert bus.redis.acl_getuser(user) is None


def _admin(url, tls, lines):
    import shlex

    import redis

    client = redis.Redis.from_url(url, ssl_ca_certs=str(tls.ca))
    for line in lines:
        client.execute_command(*shlex.split(line))


def test_a_worker_cannot_join_redis_until_it_was_added_by_add_worker(
    tmp_path, redis_server, monkeypatch
):
    from rapd3 import bus as bus_module
    from rapd3.bus.redis_bus import RedisBus
    from rapd3.hub.command import _pending, _prepare_worker, _worker_bus

    monkeypatch.setattr(bus_module, "CREDENTIALS", tmp_path / "config")
    hub = Hub(open_store(tmp_path / "store.db"))
    bus = RedisBus(redis_server.url, prefix="rapd3:tj:", retry_s=2)
    started = SimpleNamespace(redis=redis_server.url, redis_for_workers=None, site="tj")
    app = make_app(
        hub, worker_bus=_worker_bus(bus, started, hub), prepare_worker=_prepare_worker(bus, hub)
    )
    port = _free_port()
    from rapd3.hub.command import _serve_http

    _serve_http(app, port)
    client = HubClient(f"http://127.0.0.1:{port}")
    with pytest.raises(HubError, match="409.*pool add-worker"):
        client.add_worker("near")  # no password waits for it
    token = client.join_token("near")["token"]
    waiting = _pending(bus, "near")
    assert stat.S_IMODE(waiting.stat().st_mode) == 0o600
    joined = client.join(token)
    assert not waiting.exists()  # handed over once
    assert joined["bus"]["user"] == "rapd3-tj-worker-near" and len(joined["bus"]["password"]) == 64
    assert (
        hub.worker("near").bus_secret_hash
        == hashlib.sha256(joined["bus"]["password"].encode()).hexdigest()
    )
    assert "rapd3-hub" not in joined["bus"]["url"]
