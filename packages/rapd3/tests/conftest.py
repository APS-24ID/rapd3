import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import ClassVar

import h5py
import numpy as np
import pytest
from pydantic import BaseModel, ConfigDict, Field

from rapd3.runner.pipeline import Failed, Negative, OutFile, Output

FAKE_MXI = """#!{python}
import pathlib, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("mxi 9.9.9")
elif args[0] == "readtest":
    with open("calls.txt", "a") as f:
        f.write(f"readtest {args[1]}\\n")
elif args[0] in ("import", "find"):
    if "{fail}" == args[0]:
        print(f"mxi {args[0]}: cannot read the images")
        sys.exit(2)
    import os
    out = args[args.index("-o") + 1]
    pathlib.Path(out).write_text(" ".join(args))
    if args[0] == "find":
        with open("calls.txt", "a") as f:
            f.write(f"{args[1]} {'--gpu' in args} {os.environ.get('CUDA_CACHE_PATH')}\\n")
elif args[0] == "process":
    if "{fail}" == "process":
        print("mxi index: no lattice found in 12 spots")
        print("mxi process: stopped at step 3 of 8, mxi index, which failed (exit 3)")
        sys.exit(3)
    print("mxi 9.9.9 (Fake, cc 1) on host: test")
    pathlib.Path("scaled.rflx").write_text("scaled")
    print("Timing")
    print("  mxi find         1.500 s  50.0%  peak    100 MB")
    print("  mxi integrate    1.000 s  33.3%  peak    400 MB")
    print("  total            3.000 s")
elif args[0] == "merge":
    import gemmi, numpy
    out = args[args.index("-o") + 1]
    mtz = gemmi.Mtz(with_base=True)
    mtz.spacegroup = gemmi.find_spacegroup_by_name("P 1")
    mtz.set_cell_for_all(gemmi.UnitCell(10, 10, 10, 90, 90, 90))
    mtz.add_dataset("x")
    mtz.add_column("IMEAN", "J")
    mtz.add_column("FreeR_flag", "I")
    hkl = [(h, k, l) for h in range(1, 5) for k in range(5) for l in range(5)]
    rows = [[h, k, l, 1.0, 0.0 if h == 1 else 1.0] for h, k, l in hkl]
    mtz.set_data(numpy.array(rows, dtype=numpy.float32))
    mtz.write_to_file(out)
"""

FAKE_DIMPLE = """#!{python}
import sys
if sys.argv[1:] == ["--version"]:
    print("dimple 2.6.2")
else:
    print("refmac5 restr 0.2501/0.2803 -> 0.1802/0.2104")
    print("final R/Rfree 0.1802/0.2104")
"""


def _write_program(folder: Path, name: str, text: str) -> None:
    path = folder / name
    path.write_text(text.replace("{python}", sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def fake_programs(tmp_path, monkeypatch):
    """Fake mxi and dimple first on the PATH; returns a function to add them."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def install(*, dimple: bool = True, fail: str = "") -> Path:
        _write_program(bin_dir, "mxi", FAKE_MXI.replace("{fail}", fail))
        if dimple:
            _write_program(bin_dir, "dimple", FAKE_DIMPLE)
        else:
            # Hide a real dimple too (CCP4 installed on the machine running the tests).
            kept = [
                d
                for d in os.environ["PATH"].split(os.pathsep)
                if d and not (Path(d) / "dimple").exists()
            ]
            monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), *kept]))
        return bin_dir

    return install


@pytest.fixture
def nxmx(tmp_path) -> Path:
    """A master file with one external data file and one virtual dataset over it."""
    folder = tmp_path / "data"
    folder.mkdir()
    with h5py.File(folder / "x_000001.h5", "w") as f:
        f["data"] = np.zeros((5, 4, 4), dtype=np.uint16)
    with h5py.File(folder / "x_meta.h5", "w") as f:
        f["mask"] = np.zeros((4, 4), dtype=np.uint8)
    master = folder / "x_master.h5"
    with h5py.File(master, "w") as f:
        layout = h5py.VirtualLayout(shape=(5, 4, 4), dtype=np.uint16)
        layout[:] = h5py.VirtualSource("x_000001.h5", "data", shape=(5, 4, 4))
        data = f.create_group("entry/data")
        data.create_virtual_dataset("data", layout)
        data["data_000001"] = h5py.ExternalLink("x_000001.h5", "/data")
        f["entry/instrument/detector/pixel_mask"] = h5py.ExternalLink("x_meta.h5", "/mask")
    return master


def _load_contract_data():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "rapd3_contract_data", Path(__file__).with_name("contract_data.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def cd():
    """Builders of synthetic results (contract_data.py); importlib mode cannot import it."""
    return _load_contract_data()


# A pipeline for tests of the runner and the hub

PY = sys.executable


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str = "good"
    token: str | None = Field(None, json_schema_extra={"secret": True})


class Stub:
    """A pipeline whose behaviour a setting chooses."""

    name: ClassVar[str] = "stub-reduce"
    version: ClassVar[str] = "0.1"
    question: ClassVar[str] = "reduce"
    summary_version: ClassVar[str] = "reduce/1"
    Settings: ClassVar[type] = Settings
    wrappers: ClassVar[tuple] = ()
    uses_gpu: ClassVar[bool] = False
    data = None  # the contract_data module, set by the fixture

    def run(self, ctx):
        cd, mode, w = self.data, ctx.settings.mode, ctx.workdir
        log = w / "stub.log"
        call = ctx.runner.run(
            [PY, "-c", f"print('token {ctx.settings.token}')"], log_name="stub.log", version="1"
        )
        assert call.ok
        if mode == "negative":
            raise Negative(
                "could_not_index",
                "No lattice.",
                {"processing": {"timing": {}}},
                files=[OutFile("log", log, "text")],
            )
        if mode == "failed":
            raise Failed("index", "the index step crashed")
        if mode == "bug":
            return 1 / 0
        if mode == "slow":
            ctx.runner.run([PY, "-c", "import time; time.sleep(10)"], log_name="slow.log")
        ctx.progress("index", {"processing": {"fraction_indexed": 0.9}})
        ctx.progress("scale", {"processing": {"fraction_indexed": 7}})
        summary = json.loads(json.dumps(cd.REDUCE_SUMMARY))
        if mode == "invalid":
            del summary["statistics"]
        files = [
            OutFile("merged", cd.write_merged(w / "merged.mtz"), "mtz"),
            OutFile("unmerged", cd.write_unmerged(w / "scaled.mtz"), "mtz"),
        ]
        if mode != "no-log":
            files.append(OutFile("log", log, "text"))
        return Output(
            summary=summary, files=files, blocks=[{"type": "text", "title": "Log", "text": "done"}]
        )


@pytest.fixture
def stub(cd):
    Stub.data = cd
    return Stub


class StubFit:
    """A fit-ligand pipeline that reads no images: the merged file of a result and a model.

    It writes which input files it was given, and their sizes, to inputs.json.
    """

    name: ClassVar[str] = "stub-fit"
    version: ClassVar[str] = "0.1"
    question: ClassVar[str] = "fit-ligand"
    summary_version: ClassVar[str] = "fit-ligand/1"
    Settings: ClassVar[type] = Settings
    wrappers: ClassVar[tuple] = ()
    uses_gpu: ClassVar[bool] = False
    reads_images: ClassVar[bool] = False
    needs: ClassVar[dict] = {
        "merged": "result:merged",
        "model": "project_file",
        "free_set": "project_file?",
    }
    data = None

    def run(self, ctx):
        cd, w = self.data, ctx.workdir
        given = {
            k: {"path": str(i.path), "size": i.path.stat().st_size} for k, i in ctx.inputs.items()
        }
        (w / "inputs.json").write_text(json.dumps(given))
        model = ctx.inputs["model"].ref
        summary = json.loads(json.dumps(cd.FIT_SUMMARY))
        summary["model"] |= {
            "sha256": model["sha256"],
            "project_id": model["project_id"],
            "file_name": model["name"],
        }
        log = w / "fit.log"
        log.write_text("fitted\n")
        return Output(
            summary=summary,
            files=[
                OutFile("model", cd.write_model(w / "final.cif"), "mmcif"),
                OutFile("map_coefficients", cd.write_map_coefficients(w / "final.mtz"), "mtz"),
                OutFile("log", log, "text"),
            ],
        )


STUBS = {"stub-reduce": Stub, "stub-fit": StubFit}


@pytest.fixture
def stubs(cd):
    Stub.data = StubFit.data = cd
    return STUBS


# A Redis server of the tests' own, when one is installed


class RedisServer:
    """`redis-server` on a free port, keeping an append-only file it syncs on every
    write, as rapd3 asks of a Redis it uses. `restart()` kills it and starts it again
    on the same files."""

    def __init__(
        self, folder: Path, *, replica_of: int | None = None, tls=None, cert: str = "server"
    ):
        """With `tls` (the `tls` fixture's files), it serves TLS only, replicates over
        TLS and asks clients for a certificate, its own being `cert` (`server`, which
        names 127.0.0.1 and localhost, or `named`, which names neither)."""
        import shutil

        self.exe = shutil.which("redis-server")
        self.folder = folder
        self.port = _free_port()
        self.tls, self.cert = tls, cert
        scheme = "rediss" if tls else "redis"
        self.url = f"{scheme}://127.0.0.1:{self.port}/0"
        self.replica_of = replica_of
        (folder / "users.acl").touch()  # where ACL SAVE writes
        self.process = None
        self.start()

    def start(self):
        import subprocess
        import time

        import redis

        self.process = subprocess.Popen(
            [
                self.exe,
                *_tls_server_args(self.tls, self.cert, self.port),
                "--bind",
                "127.0.0.1",
                "--dir",
                str(self.folder),
                "--appendonly",
                "yes",
                "--appendfsync",
                "always",
                "--save",
                "",
                "--logfile",
                str(self.folder / "redis.log"),
                "--aclfile",
                str(self.folder / "users.acl"),
                *(["--replicaof", "127.0.0.1", str(self.replica_of)] if self.replica_of else []),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        client = self.client()
        for _ in range(200):
            try:
                client.ping()
                return
            except redis.ConnectionError:
                time.sleep(0.02)
        raise RuntimeError("redis-server did not start")

    def client(self, port: int | None = None):
        """An administrator's client: the default user, over TLS if it is served."""
        return admin_client(port or self.port, self.tls)

    def stop(self, *, kill: bool = False):
        if self.process:
            (self.process.kill if kill else self.process.terminate)()
            self.process.wait()
            self.process = None

    def restart(self, *, down_s: float = 0.0):
        import time

        self.stop(kill=True)
        time.sleep(down_s)
        self.start()


def _tls_server_args(tls, cert: str, port: int) -> list[str]:
    if tls is None:
        return ["--port", str(port)]
    return [
        "--port",
        "0",
        "--tls-port",
        str(port),
        "--tls-cert-file",
        str(getattr(tls, cert)),
        "--tls-key-file",
        str(getattr(tls, f"{cert}_key")),
        "--tls-ca-cert-file",
        str(tls.ca),
        "--tls-replication",
        "yes",
        "--tls-auth-clients",
        "yes",
    ]


def admin_client(port: int, tls=None):
    import redis

    extra = {}
    if tls is not None:
        extra = {
            "ssl": True,
            "ssl_ca_certs": str(tls.ca),
            "ssl_certfile": str(tls.client),
            "ssl_keyfile": str(tls.client_key),
            "ssl_check_hostname": False,
        }
    return redis.Redis(port=port, decode_responses=True, **extra)


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


MASTER = "rapd3test"


class SentinelCluster:
    """Three `redis-server`s, a master and two replicas, behind three Sentinels, as
    NE-CAT's shared Redis is (decision 39, amended). Each server keeps an append-only
    file and an ACL file. `failover()` moves the master; with `kill`, by killing it."""

    def __init__(
        self, folder: Path, *, tls=None, sentinel_tls: bool | None = None, cert: str = "server"
    ):
        """With `tls`, the servers serve TLS only and ask clients for certificates, and
        the Sentinels too; with `sentinel_tls` False, the Sentinels serve clients
        without TLS as well."""
        import shutil

        if shutil.which("redis-sentinel") is None:
            pytest.skip("redis-sentinel is not installed")
        folder.mkdir(parents=True, exist_ok=True)
        self.tls = tls
        self.sentinel_tls = (tls is not None) if sentinel_tls is None else sentinel_tls
        first = RedisServer(_mkdir(folder / "r0"), tls=tls, cert=cert)
        self.servers = [first] + [
            RedisServer(_mkdir(folder / f"r{i}"), replica_of=first.port, tls=tls, cert=cert)
            for i in (1, 2)
        ]
        self.sentinels = []
        for i in range(3):
            port = _free_port()
            conf = _mkdir(folder / f"s{i}") / "sentinel.conf"
            listen = f"port {port}\n"
            if tls is not None:
                # Sentinels reach the servers and each other over TLS: one without
                # TLS for clients serves a TLS port as well, for the other Sentinels.
                if self.sentinel_tls:
                    listen = f"port 0\ntls-port {port}\ntls-auth-clients yes\n"
                else:
                    listen += f"tls-port {_free_port()}\ntls-auth-clients yes\n"
                listen += (
                    f"tls-cert-file {getattr(tls, cert)}\n"
                    f"tls-key-file {getattr(tls, cert + '_key')}\n"
                    f"tls-ca-cert-file {tls.ca}\ntls-replication yes\n"
                )
                if cert == "named" and _sentinel_accepts("sentinel tls-verify-hostnames no"):
                    # As the Sentinels' administrator would set them, where Sentinel
                    # checks hostnames itself (Redis 8); older ones check the chain only.
                    listen += "sentinel tls-verify-hostnames no\n"
            conf.write_text(
                f"{listen}bind 127.0.0.1\ndir {conf.parent}\n"
                f"logfile {conf.parent / 'sentinel.log'}\n"
                f"sentinel monitor {MASTER} 127.0.0.1 {first.port} 2\n"
                f"sentinel down-after-milliseconds {MASTER} 500\n"
                f"sentinel failover-timeout {MASTER} 4000\n"
                f"sentinel parallel-syncs {MASTER} 2\n"
            )
            process = subprocess.Popen(
                [shutil.which("redis-sentinel"), str(conf)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.sentinels.append((port, process))
        hosts = ",".join(f"127.0.0.1:{port}" for port, _ in self.sentinels)
        scheme = "rediss+sentinel" if tls else "redis+sentinel"
        self.url = f"{scheme}://{hosts}/{MASTER}/0"
        if tls is not None and not self.sentinel_tls:
            self.url += "?sentinel_tls=no"
        self.settle()

    def _sentinel(self, port: int):
        client = admin_client(port, self.tls if self.sentinel_tls else None)
        client.connection_pool.connection_kwargs["socket_timeout"] = 2
        return client

    def master_port(self) -> int:
        """The master's port, as every Sentinel gives it to clients (SENTINEL MASTERS,
        which redis-py reads, and which moves only once a failover has ended)."""
        names = set()
        for port, _ in self.sentinels:
            state = self._sentinel(port).sentinel_master(MASTER)
            if state["flags"] != "master":
                raise RuntimeError(f"master is {state['flags']}")
            names.add(int(state["port"]))
        if len(names) != 1:
            raise RuntimeError(f"the Sentinels disagree: {names}")
        return names.pop()

    def server_at(self, port: int) -> "RedisServer":
        return next(s for s in self.servers if s.port == port)

    def settle(self, *, timeout: float = 30) -> None:
        """Wait until the Sentinels agree on a master that knows two linked replicas, and
        each Sentinel sees both replicas and the other two Sentinels."""
        import time

        import redis

        deadline = time.monotonic() + timeout
        while True:
            try:
                port = self.master_port()
                info = admin_client(port, self.tls).info("replication")
                linked = [
                    v for k, v in info.items() if k.startswith("slave") and v["state"] == "online"
                ]
                states = [self._sentinel(p).sentinel_master(MASTER) for p, _ in self.sentinels]
                if (
                    info["role"] == "master"
                    and len(linked) == 2
                    and all(
                        int(st["num-slaves"]) == 2
                        and int(st["num-other-sentinels"]) == 2
                        and st["flags"] == "master"
                        for st in states
                    )
                    and len(self.replicas_up()) == 2
                ):
                    return
            except (redis.RedisError, RuntimeError, KeyError):
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("the Sentinels did not settle")
            time.sleep(0.1)

    def replicas_up(self) -> list[int]:
        out = []
        for port, _ in self.sentinels[:1]:
            for replica in self._sentinel(port).sentinel_slaves(MASTER):
                if not replica["is_sdown"] and not replica["is_odown"]:
                    out.append(int(replica["port"]))
        return out

    def failover(self, *, kill: bool = True, down_s: float = 0.0) -> int:
        """Move the master to a replica; the new master's port. With `kill`, the master
        is killed (only what reached a replica survives) and started again after
        `down_s`, to come back as a replica; else Sentinel hands over in good order."""
        import time

        old = self.master_port()
        if kill:
            self.server_at(old).stop(kill=True)
        else:
            self._sentinel(self.sentinels[0][0]).execute_command("SENTINEL", "FAILOVER", MASTER)
        deadline = time.monotonic() + 30
        while True:
            try:
                new = self.master_port()
                if new != old:
                    break
            except Exception:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("no failover")
            time.sleep(0.05)
        if kill:
            time.sleep(down_s)
            self.server_at(old).start()
        return new

    def run_everywhere(self, lines: list[str]) -> None:
        """Run commands as an administrator does, in redis-cli on every server."""
        import shlex

        for server in self.servers:
            client = server.client()
            for line in lines:
                client.execute_command(*shlex.split(line))

    def stop(self) -> None:
        for _, process in self.sentinels:
            process.kill()
            process.wait()
        for server in self.servers:
            server.stop()


@pytest.fixture(scope="session")
def tls(tmp_path_factory):
    """A certificate authority of the tests' own; a certificate for this machine
    (`server`, naming localhost and 127.0.0.1, for servers and clients alike); one
    naming neither (`named`, as a certificate made out to a hostname alone); and a
    client's (`client`)."""
    import shutil
    from types import SimpleNamespace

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
        "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out",
        "ca.pem", "-days", "2", "-config", "ca.cnf", "-extensions", "ca",
    )  # fmt: skip
    names = {
        "server": "DNS:localhost, IP:127.0.0.1",
        "named": "DNS:redis.invalid",
        "client": "DNS:rapd3-client.invalid",
    }
    for name, alt in names.items():
        openssl(
            "req", "-newkey", "rsa:2048", "-nodes", "-keyout", f"{name}.key", "-out",
            f"{name}.csr", "-subj", f"/CN={name}",
        )  # fmt: skip
        (d / f"{name}.ext").write_text(
            "basicConstraints = CA:FALSE\n"
            "keyUsage = critical, digitalSignature, keyEncipherment\n"
            "extendedKeyUsage = serverAuth, clientAuth\n"
            f"subjectAltName = {alt}\n"
            "subjectKeyIdentifier = hash\nauthorityKeyIdentifier = keyid, issuer\n"
        )
        openssl(
            "x509", "-req", "-in", f"{name}.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
            "-CAcreateserial", "-out", f"{name}.pem", "-days", "2", "-extfile", f"{name}.ext",
        )  # fmt: skip
    return SimpleNamespace(
        ca=d / "ca.pem",
        cert=d / "server.pem",
        key=d / "server.key",
        **{n: d / f"{n}.pem" for n in names},
        **{f"{n}_key": d / f"{n}.key" for n in names},
    )


_ACCEPTED: dict[str, bool] = {}


def _sentinel_accepts(line: str) -> bool:
    """Whether this machine's redis-sentinel starts with a line in its configuration."""
    import shutil
    import tempfile
    import time

    if line not in _ACCEPTED:
        with tempfile.TemporaryDirectory() as folder:
            conf = Path(folder) / "sentinel.conf"
            conf.write_text(f"port {_free_port()}\nbind 127.0.0.1\ndir {folder}\n{line}\n")
            process = subprocess.Popen(
                [shutil.which("redis-sentinel"), str(conf)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.5)
            _ACCEPTED[line] = process.poll() is None
            process.kill()
            process.wait()
    return _ACCEPTED[line]


def _mkdir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture(scope="session")
def sentinel_cluster(tmp_path_factory):
    """A master, two replicas and three Sentinels, shared by the tests that leave the
    master where it is."""
    if __import__("shutil").which("redis-server") is None:
        pytest.skip("redis-server is not installed")
    cluster = SentinelCluster(tmp_path_factory.mktemp("sentinel"))
    yield cluster
    cluster.stop()


@pytest.fixture
def own_cluster(tmp_path):
    """A master, two replicas and three Sentinels for one test alone, which may fail over."""
    if __import__("shutil").which("redis-server") is None:
        pytest.skip("redis-server is not installed")
    cluster = SentinelCluster(tmp_path / "cluster")
    yield cluster
    cluster.stop()


@pytest.fixture
def new_cluster(tmp_path):
    """Makes clusters for one test, with settings (`SentinelCluster`'s), stopped after."""
    if __import__("shutil").which("redis-server") is None:
        pytest.skip("redis-server is not installed")
    made = []

    def make(**settings):
        made.append(SentinelCluster(tmp_path / f"cluster{len(made)}", **settings))
        return made[-1]

    yield make
    for cluster in made:
        cluster.stop()


def _redis_server(folder: Path):
    import shutil

    if shutil.which("redis-server") is None:
        pytest.skip("redis-server is not installed")
    return RedisServer(folder)


@pytest.fixture(scope="session")
def redis_server(tmp_path_factory):
    server = _redis_server(tmp_path_factory.mktemp("redis"))
    yield server
    server.stop()


@pytest.fixture
def own_redis(tmp_path):
    """A Redis server for one test alone, which it may restart."""
    server = _redis_server(tmp_path)
    yield server
    server.stop()


@pytest.fixture(params=["local", "redis", "sentinel"])
def new_bus(request, tmp_path):
    """Makes buses of one installation, on each back end in turn: the local one, one
    Redis server, and a master with replicas behind Sentinel."""
    import uuid

    if request.param == "local":
        from rapd3.bus import LocalBus

        def make(prefix="rapd3:t:"):
            return LocalBus(tmp_path / "bus.db", prefix=prefix)

        return make
    fixture = "redis_server" if request.param == "redis" else "sentinel_cluster"
    server = request.getfixturevalue(fixture)
    from rapd3.bus.redis_bus import RedisBus

    own = f"rapd3:t{uuid.uuid4().hex[:8]}"

    def make(prefix="rapd3:t:"):
        return RedisBus(server.url, prefix=own + prefix.removeprefix("rapd3:t"), retry_s=5)

    return make


# MongoDB: one `mongod` for the session, a one-node replica set as on a single
# machine, and a database of its own for every test, which `open_store()` and
# `rapd3 start` use through $RAPD3_MONGO and $RAPD3_MONGO_DATABASE.

INSTALL_MONGOD = (
    "the hub's tests need `mongod` on the PATH: on macOS `brew install "
    "mongodb/brew/mongodb-community`; on Linux, MongoDB's own packages "
    "(https://www.mongodb.com/docs/manual/administration/install-on-linux/)"
)


class MongoServer:
    def __init__(self, folder: Path):
        import shutil
        import socket
        import subprocess
        import time

        from pymongo import MongoClient
        from pymongo.errors import PyMongoError

        exe = shutil.which("mongod")
        if exe is None:
            pytest.fail(INSTALL_MONGOD, pytrace=False)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        (folder / "db").mkdir()
        self.process = subprocess.Popen(
            [
                exe,
                "--replSet",
                "rs0",
                "--bind_ip",
                "127.0.0.1",
                "--port",
                str(self.port),
                "--dbpath",
                str(folder / "db"),
                "--logpath",
                str(folder / "mongod.log"),
                "--setParameter",
                "transactionLifetimeLimitSeconds=60",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        admin = MongoClient(f"mongodb://127.0.0.1:{self.port}/?directConnection=true")
        deadline = time.monotonic() + 60
        while True:
            try:
                admin.admin.command(
                    "replSetInitiate",
                    {"_id": "rs0", "members": [{"_id": 0, "host": f"127.0.0.1:{self.port}"}]},
                )
                break
            except PyMongoError as error:
                if "already initialized" in str(error):
                    break
                if time.monotonic() > deadline:
                    raise RuntimeError(f"mongod did not start: {error}") from None
                time.sleep(0.1)
        while not admin.admin.command("hello").get("isWritablePrimary"):
            if time.monotonic() > deadline:
                raise RuntimeError("mongod did not become primary")
            time.sleep(0.1)
        admin.close()
        self.url = f"mongodb://127.0.0.1:{self.port}/?replicaSet=rs0"

    def stop(self):
        self.process.terminate()
        self.process.wait(30)


@pytest.fixture(scope="session")
def mongod(tmp_path_factory):
    server = MongoServer(tmp_path_factory.mktemp("mongod"))
    yield server
    server.stop()


@pytest.fixture(autouse=True)
def mongo_database(mongod, monkeypatch):
    """This test's own database, dropped after it."""
    import uuid

    from pymongo import MongoClient

    name = f"t{uuid.uuid4().hex[:12]}"
    monkeypatch.setenv("RAPD3_MONGO", mongod.url)
    monkeypatch.setenv("RAPD3_MONGO_DATABASE", name)
    yield name
    with MongoClient(mongod.url) as client:
        for db in client.list_database_names():
            if db == name or db.startswith(f"{name}_"):
                client.drop_database(db)
