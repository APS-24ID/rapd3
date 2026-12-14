import os
import plistlib
import sqlite3
import subprocess
import sys

import pytest
from alembic import command

from rapd3.cli import build_parser
from rapd3.hub import service
from rapd3.hub.command import _holder_alive
from rapd3.hub.store import _config, current_revision, engine_for, head_revision, open_store


def _args(*argv):
    return build_parser().parse_args(list(argv))


def test_the_launchd_agent_runs_rapd3_start_and_restarts_it_only_after_a_crash(tmp_path):
    args = _args(
        "service", "show", "--data", str(tmp_path / "d"), "--gpu", "--hold", "mxi-reduce=20"
    )
    plist = plistlib.loads(service.render(args, "darwin"))
    assert plist["Label"] == "org.rapd3.hub"
    assert plist["ProgramArguments"] == [
        sys.executable,
        "-m",
        "rapd3",
        "start",
        "--data",
        str((tmp_path / "d").resolve()),
        "--gpu",
        "--hold",
        "mxi-reduce=20",
    ]
    assert plist["KeepAlive"] == {"SuccessfulExit": False} and plist["RunAtLoad"] is True
    assert plist["EnvironmentVariables"]["PATH"] == os.environ["PATH"]
    assert plist["StandardOutPath"].endswith("/d/logs/service.out")


def test_the_systemd_unit_runs_rapd3_start(tmp_path):
    unit = service.render(_args("service", "show", "--data", str(tmp_path)), "linux").decode()
    assert f"ExecStart={sys.executable} -m rapd3 start --data {tmp_path.resolve()}" in unit
    assert "Restart=on-failure" in unit and "WantedBy=default.target" in unit


def test_install_writes_the_file_and_uninstall_removes_it(tmp_path, capsys):
    if sys.platform not in ("darwin", "linux"):
        pytest.skip("launchd or systemd only")
    home = tmp_path / "home"
    args = _args("service", "install", "--data", str(tmp_path / "d"), "--home", str(home))
    assert args.func(args) == 0
    file = service.where("darwin" if sys.platform == "darwin" else "linux", home)
    assert file.is_file() and (tmp_path / "d" / "logs").is_dir()
    assert "start it with:" in capsys.readouterr().out
    args = _args("service", "uninstall", "--data", str(tmp_path / "d"), "--home", str(home))
    assert args.func(args) == 0 and not file.exists()
    assert args.func(args) == 2


def test_a_store_is_copied_before_it_is_migrated(tmp_path):
    path = tmp_path / "store.db"
    engine = engine_for(f"sqlite:///{path}")
    with engine.begin() as connection:
        command.upgrade(_config(connection), "0003")
    engine.dispose()
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO events (at, kind, body) VALUES ('t', 'old', '{}')")
    open_store(path)
    kept = tmp_path / f"store.db.before-{head_revision()}"
    assert kept.is_file()
    with sqlite3.connect(kept) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0003",)
        assert db.execute("SELECT kind FROM events").fetchall() == [("old",)]
    assert current_revision(engine_for(f"sqlite:///{path}")) == head_revision()
    open_store(path)  # up to date: no second copy
    assert len(list(tmp_path.glob("store.db.before-*"))) == 1


def test_a_hub_that_stopped_does_not_hold_the_lock():
    assert _holder_alive(f"pid {os.getpid()}")
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    assert not _holder_alive(f"pid {gone.pid}")
    assert not _holder_alive("someone else")


def test_holds_are_given_as_pipeline_and_seconds():
    args = _args("start", "--hold", "mxi-reduce=20", "--hold", "dimple-refine=5.5")
    assert dict(args.hold) == {"mxi-reduce": 20.0, "dimple-refine": 5.5}
    with pytest.raises(SystemExit):
        _args("start", "--hold", "mxi-reduce")
