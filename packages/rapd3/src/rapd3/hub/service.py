"""`rapd3 service`: run one of rapd3's programs as a service of the signed-in user.

A systemd user unit on Linux, a launchd agent on macOS. What follows `--` is the
command as it would be typed, kept word for word, so nothing it is given is lost:

    rapd3 service install --now -- start --mongo ... --redis ...      the hub
    rapd3 service install --now -- outlet --redis ...                 the outlet
    rapd3 service install --now -- worker start NAME --hub ...        a worker
    rapd3 service install --now -- rapd3-necat sender follow --site F a site's program

Each is a service of its own, named after what it runs (`hub`, `outlet`,
`worker-NAME`, `sender`; `--name` for another), started again 10 s after it stops
for any reason but being told to. It runs with the PATH of the shell that installed
it, so it finds the same crystallography programs, and in the folder it was
installed from, so relative paths mean what they did.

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
import subprocess
import sys
from pathlib import Path

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
LINGER = Path("/var/lib/systemd/linger")  # a file here for each user whose services start at boot
STOP_S = 120  # longer than the hub takes to end its threads one after another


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
    if words and words[0] == "rapd3":
        words = words[1:]
    if not words:
        raise BadService("give the command to run after --, such as: -- start --gpu")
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


def launchd_plist(name: str, command: list[str], folder: Path, path_env: str, log: Path) -> bytes:
    return plistlib.dumps(
        {
            "Label": label(name),
            "ProgramArguments": command,
            "WorkingDirectory": str(folder),
            "EnvironmentVariables": {"PATH": path_env},
            "RunAtLoad": True,
            "KeepAlive": True,
            "ThrottleInterval": 10,
            "ExitTimeOut": STOP_S,
            "StandardOutPath": str(log),
            "StandardErrorPath": str(log),
        }
    )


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
            "RestartSec=10",
            "KillMode=mixed",
            f"TimeoutStopSec={STOP_S}",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


def where(system: str, home: Path, name: str) -> Path:
    if system == "darwin":
        return home / "Library" / "LaunchAgents" / f"{label(name)}.plist"
    return home / ".config" / "systemd" / "user" / unit(name)


def render(system: str, home: Path, name: str, command: list[str]) -> bytes:
    path_env, folder = os.environ.get("PATH", "/usr/bin:/bin"), Path.cwd()
    if system == "darwin":
        return launchd_plist(name, command, folder, path_env, _mac_log(name, home))
    return systemd_unit(name, command, folder, path_env).encode()


def start_commands(system: str, file: Path, name: str) -> list[list[str]]:
    if system == "darwin":
        return [["launchctl", "bootstrap", f"gui/{os.getuid()}", str(file)]]
    return [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", unit(name)],
        ["systemctl", "--user", "restart", unit(name)],
    ]


def stop_commands(system: str, file: Path, name: str) -> list[list[str]]:
    if system == "darwin":
        return [["launchctl", "bootout", f"gui/{os.getuid()}", str(file)]]
    return [["systemctl", "--user", "disable", "--now", unit(name)]]


def _system() -> str:
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform.startswith("linux"):
        return "linux"
    raise SystemExit(f"rapd3 service: not available on {sys.platform}")


def add_parser(commands) -> None:
    service = commands.add_parser(
        "service",
        help="run one of rapd3's programs as a service of this user",
        description=__doc__.split("\n\n")[0],
    )
    sub = service.add_subparsers(title="commands", metavar="COMMAND")
    for name, func, text in (
        ("install", main_install, "write a service, and start it with --now"),
        ("show", main_show, "print what install would write"),
        ("uninstall", main_uninstall, "remove a service, stopping it first with --now"),
    ):
        p = sub.add_parser(name, help=text)
        if name == "uninstall":
            p.add_argument("name", help="the service: hub, outlet, worker-NAME, sender")
        else:
            p.add_argument("--name", help="the service's name (default: after what it runs)")
        if name != "show":
            p.add_argument("--now", action="store_true", help="start or stop it now too")
        p.add_argument("--home", type=Path, default=Path.home(), help=argparse.SUPPRESS)
        if name != "uninstall":
            p.add_argument(
                "command",
                nargs="*",
                metavar="-- COMMAND",
                help="the command to run, as it would be typed: start, outlet, worker start "
                "NAME, or a site's program such as rapd3-necat sender follow, with its options",
            )
        p.set_defaults(func=func)
    service.set_defaults(func=lambda _args: service.print_help() or 0)


def _run(commands: list[list[str]]) -> int:
    for command in commands:
        done = subprocess.run(command, check=False)
        if done.returncode:
            print(f"rapd3 service: `{shlex.join(command)}` failed", file=sys.stderr)
            return 1
    return 0


def _asked(args: argparse.Namespace) -> tuple[str, list[str]] | None:
    try:
        name, command = resolve(args.command)
        name = args.name or name
        if not NAME.fullmatch(name):
            raise BadService(f"{name!r} cannot name a service")
        return name, command
    except BadService as error:
        print(f"rapd3 service: {error}", file=sys.stderr)
        return None


def main_show(args: argparse.Namespace) -> int:
    asked = _asked(args)
    if asked is None:
        return 2
    system = _system()
    print(f"# {where(system, args.home, asked[0])}")
    sys.stdout.write(render(system, args.home, *asked).decode())
    return 0


def main_install(args: argparse.Namespace) -> int:
    asked = _asked(args)
    if asked is None:
        return 2
    system, (name, _) = _system(), asked
    file = where(system, args.home, name)
    file.parent.mkdir(parents=True, exist_ok=True)
    if system == "darwin":
        _mac_log(name, args.home).parent.mkdir(parents=True, exist_ok=True)
        if args.now and file.exists():  # launchd keeps the old one until it is taken out
            subprocess.run(
                stop_commands(system, file, name)[0], check=False, stderr=subprocess.DEVNULL
            )
    file.write_bytes(render(system, args.home, *asked))
    print(f"wrote {file}")
    if system == "linux" and not (LINGER / getpass.getuser()).exists():
        print(
            "it will start when this user logs in; to start it at boot, an administrator runs:\n"
            f"  sudo loginctl enable-linger {getpass.getuser()}"
        )
    commands = start_commands(system, file, name)
    if args.now:
        return _run(commands)
    print("start it with:")
    for command in commands:
        print(f"  {shlex.join(command)}")
    return 0


def main_uninstall(args: argparse.Namespace) -> int:
    system = _system()
    file = where(system, args.home, args.name)
    if not file.exists():
        print(f"rapd3 service: no service at {file}", file=sys.stderr)
        return 2
    if args.now:
        _run(stop_commands(system, file, args.name))  # it may already be stopped
    else:
        print("if it is running, stop it first with:")
        for command in stop_commands(system, file, args.name):
            print(f"  {shlex.join(command)}")
    file.unlink()
    print(f"removed {file}")
    return 0
