"""Fixtures for the tests of every package in the workspace."""

from pathlib import Path

import pytest

# MongoDB: one `mongod` for the session, a one-node replica set as on a single
# machine, and a database of its own for each test that asks for one, which
# `open_store()` and `rapd3 start` use through $RAPD3_MONGO and
# $RAPD3_MONGO_DATABASE. Every test of the rapd3 package asks.

INSTALL_MONGOD = (
    "the hub's tests need `mongod` on the PATH: on macOS `brew install "
    "mongodb/brew/mongodb-community`; on Linux, MongoDB's own packages "
    "(https://www.mongodb.com/docs/manual/administration/install-on-linux/)"
)


# A test that hangs ends the run instead of holding it until CI gives up hours later:
# past this many seconds, every thread's stack is written to stderr, naming the test
# and the line it waits on, and the process exits. $RAPD3_TEST_LIMIT_S changes it;
# 0 turns it off, as for a debugger.
TEST_LIMIT_S = 300


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item):
    import faulthandler
    import os

    from _pytest.faulthandler import fault_handler_stderr_fd_key

    limit = float(os.environ.get("RAPD3_TEST_LIMIT_S", TEST_LIMIT_S))
    if limit > 0:
        # The terminal's stderr, which pytest keeps aside from what it captures.
        stderr = item.config.stash.get(fault_handler_stderr_fd_key, 2)
        faulthandler.dump_traceback_later(limit, exit=True, file=stderr)
    try:
        yield
    finally:
        if limit > 0:
            faulthandler.cancel_dump_traceback_later()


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
        self.log = folder / "mongod.log"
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
                str(self.log),
                "--setParameter",
                "transactionLifetimeLimitSeconds=60",
                # Each test's database is dropped, but mongod keeps its files open for
                # minutes, some 90 a test: past the limit on open files, 10240 on some
                # Macs, it dies. This closes a file 10 seconds after its last use.
                "--setParameter",
                "wiredTigerFileHandleCloseIdleTime=10",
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

    def check(self):
        """Ends the run if mongod has died: every later test would wait 30 s and fail."""
        code = self.process.poll()
        if code is not None:
            lines = self.log.read_text(errors="replace").splitlines()
            bad = [line[:600] for line in lines if '"s":"E"' in line or '"s":"F"' in line]
            said = "\n".join(bad[:5] or lines[-5:])
            pytest.exit(f"mongod died during the tests (exit {code}). Its log:\n{said}", 1)

    def stop(self):
        self.process.terminate()
        self.process.wait(30)


@pytest.fixture(scope="session")
def mongod(tmp_path_factory):
    server = MongoServer(tmp_path_factory.mktemp("mongod"))
    yield server
    server.stop()


@pytest.fixture
def mongo_database(mongod, monkeypatch):
    """This test's own database, dropped after it."""
    import uuid

    from pymongo import MongoClient

    mongod.check()
    name = f"t{uuid.uuid4().hex[:12]}"
    monkeypatch.setenv("RAPD3_MONGO", mongod.url)
    monkeypatch.setenv("RAPD3_MONGO_DATABASE", name)
    yield name
    with MongoClient(mongod.url) as client:
        for db in client.list_database_names():
            if db == name or db.startswith(f"{name}_"):
                client.drop_database(db)
