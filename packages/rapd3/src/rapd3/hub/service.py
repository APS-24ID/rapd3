"""`rapd3 service`: keep one of rapd3's programs running, on Linux or macOS.

It runs as the user who installs it, starts at boot with nobody logged in, and is
started again 10 s after it stops for any reason but being told to (ADR 0026). What
follows `--` is the command as it would be typed, kept word for word:

    rapd3 service install --now -- start --mongo ... --redis ...      the hub
    rapd3 service install --now -- outlet --redis ...                 the outlet
    rapd3 service install --now -- worker start NAME --hub ...        a worker
    rapd3 service install --now -- rapd3-necat sender follow --site F a site's program
    rapd3 service install --now --name gate -- /path/to/gate ...      any other program

Each is a service of its own, named after what it runs (`hub`, `outlet`,
`worker-NAME`, `sender`; `--name` for another). It runs with the PATH of the shell that
installed it, so it finds the same crystallography programs, and in the folder it was
installed from, so relative paths mean what they did.

On Linux it is a systemd user unit. On macOS it is a launchd daemon with `UserName`,
since an agent waits for a login at the screen and is refused the local network. Only an
administrator can put a daemon in place, and rapd3 never runs as root: it writes the file
in its own user's folder and prints the commands for a person to run. `restart` needs no
administrator on either: the program is told to stop, and the system starts it again.
`--at-login` gives a launchd agent instead, for a person's own Mac.

On stopping, only the program itself is told (SIGTERM; `KillMode=mixed`), not the
programs it runs: a worker ends its own job, and says that it did, so that the hub
queues the job again instead of taking it for failed.
"""

import argparse
import getpass
import os
import plistlib
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
LINGER = Path("/var/lib/systemd/linger")  # a file here for each user whose services start at boot
DAEMONS = Path("/Library/LaunchDaemons")
STOP_S = 120  # longer than the hub takes to end its threads one after another
AGAIN_S = 10  # from a program's end to its next start
FILES = 65536  # open files a daemon may have; launchd's own limit is 256


class BadService(ValueError):
    """The command cannot be a service."""


def _program(name: str) -> str:
    """A site's program: beside this Python first, as one installation puts them."""
    beside = Path(sys.executable).parent / name
    found = str(beside) if beside.is_file() else shutil.which(name)
    if found is None:
        raise BadService(f"{name} is not installed beside rapd3 ({beside}), nor on the PATH")
    return found


def resolve(words: list[str]) -> tuple[str, list[str]]:
    """The service's name and full command, for the command as it would be typed."""
    if words and Path(words[0]).name == "rapd3":
        words = words[1:]
    if not words:
        raise BadService("give the command to run after --, such as: -- start --gpu")
    if os.path.isabs(words[0]):  # not rapd3's: it has no name of its own
        if not os.access(words[0], os.X_OK) or os.path.isdir(words[0]):
            raise BadService(f"{words[0]} is not a program that can be run")
        return "", words
    if any(w == "--join" or w.startswith("--join=") for w in words):
        raise BadService(
            "a join token works once: join by hand first, then install the service without --join"
        )
    if words[0].startswith("rapd3-"):
        return (words[1] if len(words) > 1 else words[0]), [_program(words[0]), *words[1:]]
    from rapd3.cli import build_parser

    if words[0] not in ("start", "outlet") and words[:2] != ["worker", "start"]:
        raise BadService(f"`rapd3 {shlex.join(words[:2])}` does not go on running")
    asked = build_parser().parse_args(words)  # refuses a mistyped option now, not at boot
    name = {"start": "hub", "outlet": "outlet"}.get(words[0]) or f"worker-{asked.name}"
    return name, [sys.executable, "-m", "rapd3", *words]


def label(name: str) -> str:
    return f"org.rapd3.{name}"


def unit(name: str) -> str:
    return f"rapd3-{name}.service"


def _mac_log(name: str, home: Path) -> Path:
    return home / "Library" / "Logs" / "rapd3" / f"{name}.log"


def launchd_plist(
    name: str, command: list[str], folder: Path, path_env: str, home: Path, *, at_login: bool
) -> bytes:
    log = str(_mac_log(name, home))
    plist = {
        "Label": label(name),
        "ProgramArguments": command,
        "WorkingDirectory": str(folder),
        "EnvironmentVariables": {"PATH": path_env, "PYTHONUNBUFFERED": "1"},
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": AGAIN_S,
        "ExitTimeOut": STOP_S,
        "ProcessType": "Interactive",  # or launchd holds back its CPU and disk use
        "SoftResourceLimits": {"NumberOfFiles": FILES},
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }
    if not at_login:  # what a login would have given it
        user = getpass.getuser()
        plist["UserName"] = user
        plist["EnvironmentVariables"] |= {"HOME": str(home), "USER": user, "LOGNAME": user}
    return plistlib.dumps(plist)


def _quoted(word: str, *, command: bool = False) -> str:
    """A word as systemd reads it: `%` begins a specifier, and `$` a variable in a command."""
    word = word.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    if command:
        word = word.replace("$", "$$")
    return word if re.fullmatch(r"[\w@%+=:,./-]+", word) else f'"{word}"'


def systemd_unit(name: str, command: list[str], folder: Path, path_env: str) -> str:
    return "\n".join(
        [
            "[Unit]",
            f"Description=rapd3: {name}",
            "StartLimitIntervalSec=0",
            "",
            "[Service]",
            f"ExecStart={' '.join(_quoted(w, command=True) for w in command)}",
            f"WorkingDirectory={str(folder).replace('%', '%%')}",
            f"Environment={_quoted(f'PATH={path_env}')}",
            "Environment=PYTHONUNBUFFERED=1",
            "Restart=always",
            f"RestartSec={AGAIN_S}",
            "KillMode=mixed",
            f"TimeoutStopSec={STOP_S}",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


@dataclass(frozen=True)
class Kind:
    """How a service is kept: by systemd, or by launchd from boot or from a login."""

    system: str  # linux or darwin
    at_login: bool = False

    @property
    def daemon(self) -> bool:
        return self.system == "darwin" and not self.at_login

    def folder(self, home: Path) -> Path:
        """Where the system finds the services of this kind."""
        if self.system == "linux":
            return home / ".config" / "systemd" / "user"
        return home / "Library" / "LaunchAgents" if self.at_login else DAEMONS

    def file(self, home: Path, name: str) -> Path:
        named = unit(name) if self.system == "linux" else f"{label(name)}.plist"
        return self.folder(home) / named

    def written(self, home: Path, name: str) -> Path:
        """Where rapd3 writes it: for a daemon, a folder of its own user's."""
        if self.daemon:
            return home / ".config" / "rapd3" / "services" / f"{label(name)}.plist"
        return self.file(home, name)

    def target(self, name: str) -> str:
        """The service as launchctl names it."""
        return f"gui/{os.getuid()}/{label(name)}" if self.at_login else f"system/{label(name)}"


def render(kind: Kind, home: Path, name: str, command: list[str]) -> bytes:
    path_env, folder = os.environ.get("PATH", "/usr/bin:/bin"), Path.cwd()
    if kind.system == "darwin":
        return launchd_plist(name, command, folder, path_env, home, at_login=kind.at_login)
    return systemd_unit(name, command, folder, path_env).encode()


def start_commands(kind: Kind, home: Path, name: str) -> list[list[str]]:
    file = kind.file(home, name)
    if kind.daemon:
        put = ["sudo", "install", "-o", "root", "-g", "wheel", "-m", "644"]
        return [
            [*put, str(kind.written(home, name)), str(file)],
            ["sudo", "launchctl", "bootstrap", "system", str(file)],
        ]
    if kind.system == "darwin":
        return [["launchctl", "bootstrap", f"gui/{os.getuid()}", str(file)]]
    return [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", unit(name)],
        ["systemctl", "--user", "restart", unit(name)],
    ]


def stop_commands(kind: Kind, name: str) -> list[list[str]]:
    if kind.system == "darwin":
        return [[*(["sudo"] if kind.daemon else []), "launchctl", "bootout", kind.target(name)]]
    return [["systemctl", "--user", "disable", "--now", unit(name)]]


def log_command(kind: Kind, home: Path, name: str, lines: int, follow: bool) -> list[str]:
    if kind.system == "darwin":
        return ["tail", "-n", str(lines), *(["-F"] if follow else []), str(_mac_log(name, home))]
    command = ["journalctl", "--user", "-u", unit(name), "-n", str(lines)]
    return [*command, "-f"] if follow else [*command, "--no-pager"]


@dataclass(frozen=True)
class State:
    """What the system says of a service now."""

    running: bool = False
    pid: int | None = None
    said: str = "stopped"


def read_launchd(text: str) -> State:
    """`launchctl print`'s answer, of which only the service's own lines, one tab in."""
    said = dict(re.findall(r"^\t(\w[\w ]*) = (.*)$", text, re.M))
    pid = int(said["pid"]) if said.get("pid", "").isdigit() else None
    if pid is not None:
        return State(True, pid, "running")
    last = said.get("last exit code", "")
    return State(said=f"stopped, last exit {last}" if last[:1].isdigit() else "stopped")


def read_systemd(text: str) -> State:
    said = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    pid = int(said.get("MainPID") or 0) or None
    active, sub = said.get("ActiveState", "unknown"), said.get("SubState", "")
    if active == "active" and pid:
        return State(True, pid, "running")
    return State(said=f"{active} ({sub}), last exit {said.get('ExecMainStatus', '?')}")


def state(kind: Kind, name: str) -> State:
    if kind.system == "darwin":
        command = ["launchctl", "print", kind.target(name)]
    else:
        asked = "ActiveState,SubState,MainPID,ExecMainStatus"
        command = ["systemctl", "--user", "show", unit(name), "-p", asked]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode:
        return State(said="not started")
    return (read_launchd if kind.system == "darwin" else read_systemd)(done.stdout)


def kinds(system: str) -> list[Kind]:
    return [Kind("linux")] if system == "linux" else [Kind("darwin"), Kind("darwin", True)]


def installed(system: str, home: Path) -> list[tuple[str, Kind]]:
    """Every service in place or, for a daemon, written and waiting for an administrator."""
    found = {}
    for kind in kinds(system):
        pattern = unit("*") if system == "linux" else f"{label('*')}.plist"
        before, after = pattern.split("*")
        for folder in {kind.folder(home), kind.written(home, "x").parent}:
            for file in folder.glob(pattern):
                found[file.name[len(before) : -len(after)], kind.at_login] = kind
    return [(name, kind) for (name, _), kind in sorted(found.items())]


def _named(system: str, home: Path, name: str) -> Kind | None:
    kind = next((k for n, k in installed(system, home) if n == name), None)
    if kind is None:
        print(f"rapd3 service: no service {name}", file=sys.stderr)
    return kind


def _system() -> str:
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform.startswith("linux"):
        return "linux"
    raise SystemExit(f"rapd3 service: not available on {sys.platform}")


def add_parser(commands) -> None:
    service = commands.add_parser(
        "service",
        help="keep one of rapd3's programs running, from boot",
        description=__doc__.split("\n\n")[0],
    )
    sub = service.add_subparsers(title="commands", metavar="COMMAND")
    for name, func, text in (
        ("install", main_install, "write a service, and start it with --now"),
        ("show", main_show, "print what install would write"),
        ("status", main_status, "say whether each service is running"),
        ("restart", main_restart, "stop a service's program and see it started again"),
        ("logs", main_logs, "print the end of a service's log"),
        ("uninstall", main_uninstall, "remove a service, stopping it first with --now"),
    ):
        p = sub.add_parser(name, help=text)
        if name in ("install", "show"):
            p.add_argument("--name", help="the service's name (default: after what it runs)")
            p.add_argument(
                "--at-login",
                action="store_true",
                help="macOS only: start when this user logs in, for a person's own Mac; "
                "macOS may refuse such a service the local network",
            )
            p.add_argument(
                "command",
                nargs="*",
                metavar="-- COMMAND",
                help="the command to run, as it would be typed: start, outlet, worker start "
                "NAME, a site's program such as rapd3-necat sender follow, or with --name "
                "the whole path of any other program, with its options",
            )
        elif name == "status":
            p.add_argument("name", nargs="?", help="one service (default: all)")
        else:
            p.add_argument("name", help="the service: hub, outlet, worker-NAME, sender")
        if name in ("install", "uninstall"):
            p.add_argument("--now", action="store_true", help="start or stop it now too")
        if name == "logs":
            p.add_argument("-n", "--lines", type=int, default=50, help="how many (default: 50)")
            p.add_argument("-f", "--follow", action="store_true", help="go on as it is written")
        p.add_argument("--home", type=Path, default=Path.home(), help=argparse.SUPPRESS)
        p.set_defaults(func=func)
    service.set_defaults(func=lambda _args: service.print_help() or 0)


def _run(commands: list[list[str]]) -> int:
    for command in commands:
        done = subprocess.run(command, check=False)
        if done.returncode:
            print(f"rapd3 service: `{shlex.join(command)}` failed", file=sys.stderr)
            return 1
    return 0


def _print(commands: list[list[str]]) -> None:
    for command in commands:
        print(f"  {shlex.join(command)}")


def _asked(args: argparse.Namespace) -> tuple[Kind, str, list[str]] | None:
    try:
        if os.geteuid() == 0:
            raise BadService("run it as the user the service is to run as, without sudo")
        system = _system()
        if args.at_login and system == "linux":
            raise BadService("--at-login is for macOS; on Linux, lingering decides it")
        name, command = resolve(args.command)
        name = args.name or name
        if not name:
            raise BadService(f"give the service a name, with --name, to run {command[0]}")
        if not NAME.fullmatch(name):
            raise BadService(f"{name!r} cannot name a service")
        return Kind(system, args.at_login), name, command
    except BadService as error:
        print(f"rapd3 service: {error}", file=sys.stderr)
        return None


def main_show(args: argparse.Namespace) -> int:
    asked = _asked(args)
    if asked is None:
        return 2
    kind, name, command = asked
    print(f"# {kind.file(args.home, name)}")
    sys.stdout.write(render(kind, args.home, name, command).decode())
    return 0


def main_install(args: argparse.Namespace) -> int:
    asked = _asked(args)
    if asked is None:
        return 2
    kind, name, command = asked
    other = Kind(kind.system, not kind.at_login)
    if kind.system == "darwin" and other.file(args.home, name).exists():
        print(
            f"rapd3 service: {name} is already a service that starts at "
            f"{'login' if other.at_login else 'boot'}; run `rapd3 service uninstall {name} --now` "
            "first, or it would run twice",
            file=sys.stderr,
        )
        return 2
    file, again = kind.written(args.home, name), kind.file(args.home, name).exists()
    file.parent.mkdir(parents=True, exist_ok=True)
    if kind.system == "darwin":
        _mac_log(name, args.home).parent.mkdir(parents=True, exist_ok=True)
        if args.now and again and not kind.daemon:  # launchd keeps the old one until it is out
            subprocess.run(stop_commands(kind, name)[0], check=False, stderr=subprocess.DEVNULL)
    file.write_bytes(render(kind, args.home, name, command))
    print(f"wrote {file}")
    if kind.system == "linux" and not (LINGER / getpass.getuser()).exists():
        print(
            "it will start when this user logs in; to start it at boot, an administrator runs:\n"
            f"  sudo loginctl enable-linger {getpass.getuser()}"
        )
    commands = start_commands(kind, args.home, name)
    if kind.daemon:
        print("an administrator puts it in place and starts it, now and at every boot, with:")
        _print([*(stop_commands(kind, name) if again else []), *commands])
        if again:
            print("if the last says Input/output error, the old one is still ending: run it again")
        print(
            "if it reads a network drive, allow Full Disk Access, in System Settings, Privacy &\n"
            f"Security, to {os.path.realpath(command[0])}"
        )
        return 0
    if args.now:
        return _run(commands)
    print("start it with:")
    _print(commands)
    return 0


def main_status(args: argparse.Namespace) -> int:
    """0 if every service asked about is running, else 1."""
    system = _system()
    found = installed(system, args.home)
    if args.name:
        found = [(n, k) for n, k in found if n == args.name]
    if not found:
        print(f"rapd3 service: no service{' ' + args.name if args.name else 's'}", file=sys.stderr)
        return 2
    all_running = True
    for name, kind in found:
        now, notes = state(kind, name), []
        file, written = kind.file(args.home, name), kind.written(args.home, name)
        if now.pid:
            notes.append(f"process {now.pid}")
        if kind.at_login:
            notes.append("starts at login")
        if not file.exists():
            notes.append("written, but not put in place by an administrator")
        elif written.exists() and written.read_bytes() != file.read_bytes():
            notes.append("changed since an administrator put it in place")
        all_running &= now.running
        print(f"{name:<20} {now.said}{''.join(f', {n}' for n in notes)}")
    return 0 if all_running else 1


def main_restart(args: argparse.Namespace) -> int:
    system = _system()
    kind = _named(system, args.home, args.name)
    if kind is None:
        return 2
    if system == "linux":
        return _run([["systemctl", "--user", "restart", unit(args.name)]])
    was = state(kind, args.name)
    if was.pid is None:
        print(f"rapd3 service: {args.name} is not running ({was.said})", file=sys.stderr)
        return 1
    try:
        os.kill(was.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass  # it ended by itself just now
    except PermissionError:
        print(f"rapd3 service: {args.name} runs as another user", file=sys.stderr)
        return 1
    print(f"told {args.name} (process {was.pid}) to stop; waiting for it to start again")
    until = time.monotonic() + STOP_S + 2 * AGAIN_S
    while time.monotonic() < until:
        now = state(kind, args.name)
        if now.pid not in (None, was.pid):
            print(f"{args.name} is running, process {now.pid}")
            return 0
        time.sleep(0.5)
    print(f"rapd3 service: {args.name} has not started again", file=sys.stderr)
    return 1


def main_logs(args: argparse.Namespace) -> int:
    kind = _named(_system(), args.home, args.name)
    if kind is None:
        return 2
    try:
        command = log_command(kind, args.home, args.name, args.lines, args.follow)
        return subprocess.run(command, check=False).returncode
    except KeyboardInterrupt:  # how following ends
        return 0


def main_uninstall(args: argparse.Namespace) -> int:
    kind = _named(_system(), args.home, args.name)
    if kind is None:
        return 2
    file, written = kind.file(args.home, args.name), kind.written(args.home, args.name)
    stop = stop_commands(kind, args.name)
    if kind.daemon:
        written.unlink(missing_ok=True)
        if file.exists():
            print("an administrator stops and removes it with:")
            _print([*stop, ["sudo", "rm", str(file)]])
        else:
            print(f"removed {written}")
        return 0
    if args.now:
        _run(stop)  # it may already be stopped
    else:
        print("if it is running, stop it first with:")
        _print(stop)
    file.unlink()
    print(f"removed {file}")
    return 0
