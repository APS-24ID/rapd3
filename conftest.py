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


@pytest.fixture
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
