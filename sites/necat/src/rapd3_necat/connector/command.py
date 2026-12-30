"""`rapd3-necat connector run` and `rapd3-necat connector look`."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from collections import Counter
from pathlib import Path

from pymongo.errors import PyMongoError

from rapd3_necat.connector import records
from rapd3_necat.connector.authenticator import Authenticator
from rapd3_necat.connector.config import ConnectorConfig, load
from rapd3_necat.connector.database import Database
from rapd3_necat.connector.follow import Connector, Hub, everything
from rapd3_necat.connector.home import Home
from rapd3_necat.connector.scope import Scope
from rapd3_necat.sender.config import ConfigError


def add_parser(commands: argparse._SubParsersAction) -> None:
    connector = commands.add_parser(
        "connector", help="join rapd3 to the Authenticator, the home of people and samples"
    )
    sub = connector.add_subparsers(title="commands", metavar="COMMAND")
    connector.set_defaults(func=lambda _args: connector.print_help() or 0)
    run = sub.add_parser(
        "run",
        help="send rapd3 the Authenticator's records, and carry changes back",
        description="Without [authenticator] in the settings nothing is carried back: "
        "rapd3 is told that the records cannot be changed from there.",
    )
    look = sub.add_parser(
        "look",
        help="read the Authenticator's database and say what would be sent (sends nothing)",
    )
    for one, func in ((run, run_run), (look, run_look)):
        one.add_argument("--config", type=Path, required=True, help="the settings (TOML)")
        one.set_defaults(func=func)


def _made(args: argparse.Namespace, *, write: bool) -> tuple[ConnectorConfig, Home] | None:
    try:
        config = load(args.config)
        database = Database(config.database_url(), config.database)
        auth = config.authenticator if write else None
        auth = auth and Authenticator(auth.url, auth.secret(), auth.ca)
        return config, Home(database, auth, Scope(config.only))
    except (ConfigError, OSError, PyMongoError) as e:
        print(f"rapd3-necat: {e}", file=sys.stderr)
        return None


def run_run(args: argparse.Namespace) -> int:
    made = _made(args, write=True)
    if made is None:
        return 2
    config, home = made
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        hub = Hub(config.rapd3.url, config.rapd3.secret(), config.rapd3.ca)
    except (ConfigError, OSError) as e:
        print(f"rapd3-necat: {e}", file=sys.stderr)
        return 2
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    Connector(home, hub, compare_every_h=config.compare_every_h).run(stop)
    return 0


def run_look(args: argparse.Namespace) -> int:
    made = _made(args, write=False)
    if made is None:
        return 2
    _, home = made
    try:
        home.scope.look(home.db)
        for kind in records.KINDS:
            noted: Counter = Counter()

            def note(_id: str, text: str, noted=noted) -> None:
                noted[text] += 1

            count = sum(1 for _ in everything(home, kind, note))
            print(f"{kind}: {count}")
            for text, n in noted.most_common():
                print(f"  {n} {text}")
    except PyMongoError as e:
        print(f"rapd3-necat: {e}", file=sys.stderr)
        return 2
    return 0
