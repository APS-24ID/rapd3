import getpass
import os
import plistlib
import shutil
import signal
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


def _render(system, tmp_path, *words, at_login=False):
    kind = service.Kind(system, at_login)
    return service.render(kind, tmp_path, *service.resolve(list(words)))


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """macOS as `rapd3 service` sees it, whatever this machine is; the commands it ran,
    and a daemon folder standing in for the system's."""
    daemons = tmp_path / "LaunchDaemons"
    daemons.mkdir()
    monkeypatch.setattr(service, "DAEMONS", daemons)
    monkeypatch.setattr(service.sys, "platform", "darwin")
    ran = []

    def run(command, **_):
        ran.append(command)
        return subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr(service.subprocess, "run", run)
    return daemons, ran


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


def test_the_launchd_daemon_runs_as_its_user_with_what_a_login_gives(tmp_path):
    plist = plistlib.loads(_render("darwin", tmp_path, *HUB))
    assert plist["Label"] == "org.rapd3.hub"
    assert plist["ProgramArguments"] == [sys.executable, "-m", "rapd3", *HUB]
    assert plist["KeepAlive"] is True and plist["RunAtLoad"] is True
    assert plist["StandardOutPath"] == str(tmp_path / "Library/Logs/rapd3/hub.log")
    user, env = getpass.getuser(), plist["EnvironmentVariables"]
    assert plist["UserName"] == env["USER"] == user
    assert (env["HOME"], env["PATH"]) == (str(tmp_path), os.environ["PATH"])
    assert plist["ProcessType"] == "Interactive"
    assert plist["SoftResourceLimits"]["NumberOfFiles"] > 256


def test_a_launchd_agent_is_its_logins(tmp_path):
    plist = plistlib.loads(_render("darwin", tmp_path, *HUB, at_login=True))
    assert "UserName" not in plist and "HOME" not in plist["EnvironmentVariables"]


def test_another_program_needs_its_whole_path_and_a_name(tmp_path, capsys):
    words = [sys.executable, "gate.py", "--join", "x"]
    assert service.resolve(words) == ("", words)
    args = _args("service", "show", "--", *words)
    assert args.func(args) == 2 and "--name" in capsys.readouterr().err
    args = _args("service", "show", "--name", "gate", "--", *words)
    assert args.func(args) == 0 and "gate.py" in capsys.readouterr().out
    with pytest.raises(service.BadService, match="not a program"):
        service.resolve([str(tmp_path / "none")])
    whole = service.resolve([str(tmp_path / "rapd3"), "outlet"])
    assert whole == service.resolve(["outlet"])


def test_a_service_is_not_installed_as_root(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(service.os, "geteuid", lambda: 0)
    args = _args("service", "install", "--home", str(tmp_path), "--", *HUB)
    assert args.func(args) == 2 and "without sudo" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_a_daemon_is_written_for_an_administrator_and_nothing_is_run(mac, tmp_path, capsys):
    daemons, ran = mac
    home = tmp_path / "home"
    install = _args("service", "install", "--now", "--home", str(home), "--", *HUB)
    assert install.func(install) == 0
    written, there = (
        home / ".config/rapd3/services/org.rapd3.hub.plist",
        daemons / "org.rapd3.hub.plist",
    )
    out = capsys.readouterr().out
    assert written.is_file() and list(daemons.iterdir()) == ran == []
    assert f"sudo install -o root -g wheel -m 644 {written} {there}" in out
    assert f"sudo launchctl bootstrap system {there}" in out and "bootout" not in out

    status = _args("service", "status", "--home", str(home))
    assert status.func(status) == 1
    assert "not put in place" in capsys.readouterr().out
    shutil.copy(written, there)
    ran.clear()
    assert install.func(install) == 0 and ran == []
    assert "sudo launchctl bootout system/org.rapd3.hub" in capsys.readouterr().out
    written.write_bytes(b"other")
    assert status.func(status) == 1
    assert "changed since" in capsys.readouterr().out

    both = _args("service", "install", "--at-login", "--home", str(home), "--", *HUB)
    assert both.func(both) == 2 and "run twice" in capsys.readouterr().err

    remove = _args("service", "uninstall", "hub", "--now", "--home", str(home))
    ran.clear()
    assert remove.func(remove) == 0 and ran == []
    assert f"sudo rm {there}" in capsys.readouterr().out
    assert not written.exists() and there.exists()
    there.unlink()
    assert remove.func(remove) == 2


def test_restart_on_macos_stops_the_program_and_waits_for_the_next(mac, tmp_path, monkeypatch):
    daemons, _ = mac
    (daemons / "org.rapd3.hub.plist").touch()
    pids, told = [100, 100, None, 200], []
    monkeypatch.setattr(service, "state", lambda *_: service.State(True, pids.pop(0)))
    monkeypatch.setattr(service.os, "kill", lambda pid, sig: told.append((pid, sig)))
    monkeypatch.setattr(service.time, "sleep", lambda _s: None)
    args = _args("service", "restart", "hub", "--home", str(tmp_path))
    assert args.func(args) == 0
    assert told == [(100, signal.SIGTERM)] and pids == []


def test_what_each_system_says_of_a_service_is_read_alike():
    inner = "\tspawn type = interactive (4)\n\tendpoints = {\n\t\tpid = 7\n\t}\n"
    said = "system/org.rapd3.hub = {\n\tstate = running\n\tpid = 42\n" + inner
    assert service.read_launchd(said + "\tlast exit code = (never exited)\n}") == service.State(
        True, 42, "running"
    )
    ended = service.read_launchd("x = {\n\tstate = not running\n\tlast exit code = 1\n" + inner)
    assert (ended.running, ended.pid, ended.said) == (False, None, "stopped, last exit 1")
    up = "ActiveState=active\nSubState=running\nMainPID=42\nExecMainStatus=0\n"
    assert service.read_systemd(up) == service.State(True, 42, "running")
    down = "ActiveState=activating\nSubState=auto-restart\nMainPID=0\nExecMainStatus=1\n"
    assert service.read_systemd(down).said == "activating (auto-restart), last exit 1"


def test_the_log_is_the_journal_or_the_file(tmp_path):
    linux, mac = service.Kind("linux"), service.Kind("darwin")
    assert service.log_command(linux, tmp_path, "hub", 5, True) == [
        *("journalctl", "--user", "-u", "rapd3-hub.service", "-n", "5", "-f")
    ]
    log = str(tmp_path / "Library/Logs/rapd3/hub.log")
    assert service.log_command(mac, tmp_path, "hub", 5, False) == ["tail", "-n", "5", log]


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


@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_install_writes_the_file_and_uninstall_removes_it(system, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(service.sys, "platform", system)
    home, at_login = tmp_path / "home", ["--at-login"] if system == "darwin" else []
    args = _args("service", "install", *at_login, "--home", str(home), "--", *HUB)
    assert args.func(args) == 0
    file = service.Kind(system, bool(at_login)).file(home, "hub")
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
