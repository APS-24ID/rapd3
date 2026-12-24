import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from rapd3.cli import build_parser
from rapd3.hub import service
from rapd3.hub.command import LOCK, _holder_alive, _renew_bus_lock


def _args(*argv):
    return build_parser().parse_args(list(argv))


HUB = [
    "start",
    "--data",
    "/srv/rapd3",
    "--mongo",
    "mongodb://rapd3@a:27017,b:27017/?replicaSet=rs0&authSource=admin",
    "--redis",
    "redis+sentinel://rapd3-hub@a:26379,b:26379/main/0",
    "--storage",
    "beam=/data",
    "--no-worker",
]


def _render(system, tmp_path, *words):
    return service.render(system, tmp_path, *service.resolve(list(words)))


def test_the_command_is_kept_word_for_word_and_names_the_service(tmp_path):
    assert service.resolve(HUB) == ("hub", [sys.executable, "-m", "rapd3", *HUB])
    assert service.resolve(["rapd3", *HUB]) == service.resolve(HUB)
    assert service.resolve(["outlet", "--site", "x"])[0] == "outlet"
    assert service.resolve(["worker", "start", "box", "--gpu"])[0] == "worker-box"
    args = _args("service", "install", "--now", "--name", "hub2", "--", *HUB)
    assert (args.command, args.name, args.now) == (HUB, "hub2", True)


def test_a_sites_program_is_found_beside_rapd3(tmp_path, monkeypatch):
    program = tmp_path / "rapd3-site"
    program.touch()
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    words = ["rapd3-site", "sender", "follow", "--site", "f.toml"]
    assert service.resolve(words) == ("sender", [str(program), *words[1:]])
    with pytest.raises(service.BadService, match="rapd3-other is not installed"):
        service.resolve(["rapd3-other", "sender"])


@pytest.mark.parametrize(
    ("words", "why"),
    [
        ([], "after --"),
        (["process", "x.h5"], "does not go on running"),
        (["worker", "benchmark", "x.h5"], "does not go on running"),
        (["worker", "start", "box", "--join", "T"], "works once"),
    ],
)
def test_what_cannot_be_a_service_is_refused(words, why, capsys):
    args = _args("service", "show", "--", *words)
    assert args.func(args) == 2
    assert why in capsys.readouterr().err


def test_a_mistyped_option_is_refused_before_anything_is_written(tmp_path):
    args = _args("service", "install", "--home", str(tmp_path), "--", "start", "--redsi", "x")
    with pytest.raises(SystemExit):
        args.func(args)
    assert list(tmp_path.iterdir()) == []


def test_the_launchd_agent_runs_the_command_and_restarts_it(tmp_path):
    plist = plistlib.loads(_render("darwin", tmp_path, *HUB))
    assert plist["Label"] == "org.rapd3.hub"
    assert plist["ProgramArguments"] == [sys.executable, "-m", "rapd3", *HUB]
    assert plist["KeepAlive"] is True and plist["RunAtLoad"] is True
    assert plist["EnvironmentVariables"]["PATH"] == os.environ["PATH"]
    assert plist["StandardOutPath"] == str(tmp_path / "Library/Logs/rapd3/hub.log")


def test_the_systemd_unit_tells_only_the_program_to_stop(tmp_path):
    unit = _render("linux", tmp_path, *HUB).decode()
    assert f"ExecStart={sys.executable} -m rapd3 start --data /srv/rapd3 --mongo " in unit
    assert '"mongodb://rapd3@a:27017,b:27017/?replicaSet=rs0&authSource=admin"' in unit
    for line in ("Restart=always", "KillMode=mixed", "WantedBy=default.target"):
        assert line in unit.splitlines()


def test_what_systemd_would_expand_is_escaped():
    text = service.systemd_unit("x", ["/bin/x", "50%", "$HOME", 'a "b"'], Path("/a%b"), "/p q")
    assert 'ExecStart=/bin/x 50%% "$$HOME" "a \\"b\\""' in text
    assert "WorkingDirectory=/a%%b" in text and 'Environment="PATH=/p q"' in text


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="systemd only")
def test_systemd_accepts_the_unit(tmp_path):
    file = tmp_path / "rapd3-hub.service"
    file.write_bytes(_render("linux", tmp_path, *HUB))
    done = subprocess.run(
        ["systemd-analyze", "verify", str(file)], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0 and "rapd3-hub" not in done.stderr, done.stderr


def test_install_writes_the_file_and_uninstall_removes_it(tmp_path, capsys):
    if sys.platform not in ("darwin", "linux"):
        pytest.skip("launchd or systemd only")
    home = tmp_path / "home"
    args = _args("service", "install", "--home", str(home), "--", *HUB)
    assert args.func(args) == 0
    file = service.where("darwin" if sys.platform == "darwin" else "linux", home, "hub")
    assert file.is_file()
    assert "start it with:" in capsys.readouterr().out
    args = _args("service", "uninstall", "hub", "--home", str(home))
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
