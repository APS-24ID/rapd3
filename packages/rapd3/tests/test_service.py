import os
import plistlib
import subprocess
import sys

import pytest

from rapd3.cli import build_parser
from rapd3.hub import service
from rapd3.hub.command import LOCK, _holder_alive, _renew_bus_lock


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


def test_the_hub_goes_on_when_it_cannot_renew_its_lock_in_the_message_layer(caplog):
    """Redis away for longer than its retries: renewing fails, the hub does not."""

    class Bus:
        away = True
        held: dict = {}

        def set_key(self, key, value, ttl_s):
            if self.away:
                raise ConnectionError("the message layer is away")
            self.held[key] = (value, ttl_s)

    bus = Bus()
    assert _renew_bus_lock(bus, "pid 1 on here") is False
    assert "could not renew the lock in the message layer" in caplog.text
    bus.away = False
    assert _renew_bus_lock(bus, "pid 1 on here") is True
    assert bus.held == {LOCK: ("pid 1 on here", 15)}
