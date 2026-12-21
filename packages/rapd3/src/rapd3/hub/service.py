"""`rapd3 service`: run `rapd3 start` as a service of the signed-in user.

A launchd agent on macOS, a systemd user unit on Linux. Either starts rapd3 when
the user logs in (and, for systemd, at boot if the user has lingering enabled),
restarts it if it stops on its own, and stops it with SIGTERM, which `rapd3
start` handles by finishing cleanly. The service runs with the PATH of the shell
that installed it, so it finds the same crystallography programs.

`install` writes the file and says how to start it; with `--now` it also starts
it. `uninstall` stops it and removes the file. `show` prints what `install`
would write.
"""

import argparse
import os
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path

LABEL = "org.rapd3.hub"
UNIT = "rapd3-hub.service"


def _command(args: argparse.Namespace, data: Path) -> list[str]:
    command = [sys.executable, "-m", "rapd3", "start", "--data", str(data)]
    if args.gpu:
        command.append("--gpu")
    if args.threads:
        command += ["-j", str(args.threads)]
    if args.no_worker:
        command.append("--no-worker")
    if args.port:
        command += ["--port", str(args.port)]
    if args.sign_in:
        command += ["--sign-in", str(args.sign_in.expanduser().resolve())]
    for hold in args.hold:
        command += ["--hold", hold]
    return command


def launchd_plist(command: list[str], data: Path, path_env: str) -> bytes:
    logs = data / "logs"
    return plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": command,
            "WorkingDirectory": str(data),
            "EnvironmentVariables": {"PATH": path_env},
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},  # restart after a crash, not a clean stop
            "ThrottleInterval": 10,
            "ExitTimeOut": 60,
            "StandardOutPath": str(logs / "service.out"),
            "StandardErrorPath": str(logs / "service.out"),
        }
    )


def systemd_unit(command: list[str], data: Path, path_env: str) -> str:
    return "\n".join(
        [
            "[Unit]",
            "Description=rapd3: the hub and a worker",
            "After=network-online.target",
            "",
            "[Service]",
            f"ExecStart={shlex.join(command)}",
            f"WorkingDirectory={data}",
            f"Environment=PATH={path_env}",
            "Restart=on-failure",
            "RestartSec=10",
            "KillSignal=SIGTERM",
            "TimeoutStopSec=60",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


def where(system: str, home: Path) -> Path:
    if system == "darwin":
        return home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    return home / ".config" / "systemd" / "user" / UNIT


def render(args: argparse.Namespace, system: str) -> bytes:
    data = args.data.expanduser().resolve()
    command = _command(args, data)
    path_env = os.environ.get("PATH", "/usr/bin:/bin")
    if system == "darwin":
        return launchd_plist(command, data, path_env)
    return systemd_unit(command, data, path_env).encode()


def start_commands(system: str, file: Path) -> list[list[str]]:
    if system == "darwin":
        return [["launchctl", "bootstrap", f"gui/{os.getuid()}", str(file)]]
    return [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", UNIT],
    ]


def stop_commands(system: str, file: Path) -> list[list[str]]:
    if system == "darwin":
        return [["launchctl", "bootout", f"gui/{os.getuid()}", str(file)]]
    return [["systemctl", "--user", "disable", "--now", UNIT]]


def _system() -> str:
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform.startswith("linux"):
        return "linux"
    raise SystemExit(f"rapd3 service: not available on {sys.platform}")


def add_parser(commands, default_data: Path) -> None:
    service = commands.add_parser(
        "service", help="run rapd3 as a service of this user", description=__doc__.split("\n\n")[0]
    )
    sub = service.add_subparsers(title="commands", metavar="COMMAND")
    for name, func, text in (
        ("install", main_install, "write the service, and start it with --now"),
        ("show", main_show, "print what install would write"),
        ("uninstall", main_uninstall, "stop the service and remove it"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument(
            "--data",
            type=Path,
            default=default_data,
            help=f"rapd3's folder (default: {default_data})",
        )
        if name != "uninstall":
            p.add_argument("--gpu", action="store_true")
            p.add_argument("-j", "--threads", type=int, default=0)
            p.add_argument("--no-worker", action="store_true")
            p.add_argument("--port", type=int)
            p.add_argument("--sign-in", type=Path, metavar="FILE", help="as for rapd3 start")
            p.add_argument("--hold", action="append", default=[], metavar="PIPELINE=SECONDS")
        if name != "show":
            p.add_argument("--now", action="store_true", help="start or stop it now too")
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


def main_show(args: argparse.Namespace) -> int:
    system = _system()
    print(f"# {where(system, args.home)}")
    sys.stdout.write(render(args, system).decode())
    return 0


def main_install(args: argparse.Namespace) -> int:
    system = _system()
    file = where(system, args.home)
    file.parent.mkdir(parents=True, exist_ok=True)
    (args.data.expanduser().resolve() / "logs").mkdir(parents=True, exist_ok=True)
    file.write_bytes(render(args, system))
    print(f"wrote {file}")
    commands = start_commands(system, file)
    if args.now:
        return _run(commands)
    print("start it with:")
    for command in commands:
        print(f"  {shlex.join(command)}")
    return 0


def main_uninstall(args: argparse.Namespace) -> int:
    system = _system()
    file = where(system, args.home)
    if not file.exists():
        print(f"rapd3 service: no service at {file}", file=sys.stderr)
        return 2
    if args.now:
        _run(stop_commands(system, file))  # it may already be stopped
    else:
        print("if it is running, stop it first with:")
        for command in stop_commands(system, file):
            print(f"  {shlex.join(command)}")
    file.unlink()
    print(f"removed {file}")
    return 0
