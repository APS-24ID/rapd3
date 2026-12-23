"""`rapd3 connector`: the programs that join rapd3 to a site's other systems."""

import argparse
import os
import sys
from pathlib import Path

import httpx

from rapd3.hub.client import HubError


def add_parser(commands, data, connect) -> None:
    """`data(parser)` adds `--data`; `connect(args, name)` gives the hub's client."""
    connector = commands.add_parser(
        "connector",
        help="the programs that join rapd3 to a site's other systems",
        description="A connector brings records of people and samples in from the system "
        "they live in, and carries changes made in rapd3 back to it.",
    )
    sub = connector.add_subparsers(dest="connector_command", required=True)
    add = sub.add_parser("add", help="a token for a connector; a new one ends the one before")
    add.add_argument("name", help="lower-case letters, digits, _ and -; its records carry it")
    add.add_argument(
        "--token-file", type=Path, required=True, help="where to write the token, mode 600"
    )
    listed = sub.add_parser("list", help="each connector, when it was last heard, what waits")
    remove = sub.add_parser(
        "remove", help="end its token and refuse what waits for it; its records stay"
    )
    remove.add_argument("name")
    for one, func in ((add, main_add), (listed, main_list), (remove, main_remove)):
        one.add_argument("--hub", help="the hub's address (default: the one running on --data)")
        data(one)
        one.set_defaults(func=func, connect=connect)
    check = sub.add_parser(
        "check",
        help="try a connector out against a stand-in for the hub",
        description="Plays rapd3 to a connector and says what it does right and wrong. It "
        "asks for records to be made, changed and retired, so join the connector to a TEST "
        "COPY of your system, never to the one in use.",
    )
    check.add_argument("--listen", default="127.0.0.1:8739", help="default: %(default)s")
    check.add_argument("--token-file", type=Path, required=True, help="made for the connector")
    check.add_argument(
        "--patience", type=float, default=60, help="seconds to wait for it at each step"
    )
    check.set_defaults(func=main_check)


def _asked(args, name: str, call) -> int:
    client = args.connect(args, f"connector {name}")
    if client is None:
        return 2
    try:
        call(client)
    except (HubError, httpx.HTTPError, OSError) as error:
        print(f"rapd3 connector {name}: {error}", file=sys.stderr)
        return 2
    return 0


def write_token(path: Path, token: str) -> None:
    """Readable by its owner alone, also where a file was there before."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(token + "\n")


def main_add(args: argparse.Namespace) -> int:
    def call(client) -> None:
        write_token(args.token_file, client.add_connector(args.name)["token"])
        print(f"connector {args.name}: its token is in {args.token_file}")

    return _asked(args, "add", call)


def main_list(args: argparse.Namespace) -> int:
    def call(client) -> None:
        found = client.connectors()
        if not found:
            print("no connectors: every record of people and samples lives in rapd3")
        for c in found:
            kinds = ", ".join(c["kinds"]) or "nothing yet"
            heard = f"last heard {c['heard'][:19]} UTC" if c["heard"] else "never heard"
            print(f"{c['name']}: home to {kinds}; {heard}; {c['waiting']} changes waiting")

    return _asked(args, "list", call)


def main_remove(args: argparse.Namespace) -> int:
    def call(client) -> None:
        client.remove_connector(args.name)
        print(f"connector {args.name} removed: its token no longer works; its records stay")

    return _asked(args, "remove", call)


def main_check(args: argparse.Namespace) -> int:
    from rapd3.hub.connector_check import run

    return run(args.listen, args.token_file, args.patience)
