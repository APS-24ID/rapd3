"""`rapd3-necat copier follow`, `status` and `retry`."""

from __future__ import annotations

import argparse
import fcntl
import logging
import os
import signal
import sqlite3
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from rapd3.bus import open_bus
from rapd3.hub.client import HubClient
from rapd3_necat.copier.config import ConfigError, CopierConfig, load
from rapd3_necat.copier.follow import Copier, OtherLog
from rapd3_necat.copier.hub import Hub
from rapd3_necat.copier.state import State

log = logging.getLogger("rapd3_necat.copier")

STATE = "copier.db"
UMASK = 0o027  # nothing the copier makes is open to people outside its group


def add_parser(commands: argparse._SubParsersAction) -> None:
    copier = commands.add_parser(
        "copier", help="put finished results' files in the users' process directories"
    )
    sub = copier.add_subparsers(title="commands", metavar="COMMAND")
    copier.set_defaults(func=lambda _args: copier.print_help() or 0)

    follow = sub.add_parser(
        "follow",
        help="copy each result as it finishes, if the site file switches the copier on",
        description="Follow rapd3's events and copy each finished result's files, checked "
        "against their recorded sha256. Does nothing unless the site file has "
        "`enabled = true` under [copier].",
    )
    follow.add_argument(
        "--dry-run",
        action="store_true",
        help="say what would be written, for the results still on the stream and then each "
        "new one, even if the copier is switched off; writes nothing",
    )
    follow.set_defaults(func=run_follow)

    status = sub.add_parser("status", help="how many results were copied, and which were not")
    status.set_defaults(func=run_status)

    retry = sub.add_parser("retry", help="try results again that were refused or given up")
    retry.add_argument("results", nargs="*", metavar="RESULT", help="default: all not copied")
    retry.set_defaults(func=run_retry)
    for command in (follow, status, retry):
        command.add_argument("--site", type=Path, required=True, help="the site file (TOML)")


def _config(args: argparse.Namespace) -> CopierConfig | None:
    try:
        return load(args.site)
    except (ConfigError, OSError, ValueError) as e:
        print(f"rapd3-necat: {e}", file=sys.stderr)
        return None


@contextmanager
def _state(config: CopierConfig, dry_run: bool) -> Iterator[State]:
    """The copier's state, held by one copier at a time; a dry run's is in memory."""
    if dry_run:
        state = State(":memory:")
        try:
            yield state
        finally:
            state.close()
        return
    config.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(config.state / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ConfigError(f"another copier is running with {config.state}") from None
        state = State(config.state / STATE)
        try:
            yield state
        finally:
            state.close()


def run_follow(args: argparse.Namespace, stop: threading.Event | None = None) -> int:
    config = _config(args)
    if config is None:
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not config.enabled and not args.dry_run:
        print(
            f"rapd3-necat: the copier is switched off; `enabled = true` under [copier] in "
            f"{args.site} switches it on, and --dry-run shows what it would write"
        )
        return 0
    if stop is None:
        stop = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
    os.umask(UMASK)
    t = config.rapd3
    try:
        with _state(config, args.dry_run) as state:
            bus = open_bus(
                local=config.state / "unused.db",  # there is always a Redis address
                redis=t.url,
                site=t.site,
                username=t.username,
                password=t.password(),
                sentinel_password=t.sentinel_password(),
                **{k: str(v) if (v := getattr(t, k)) else None for k in ("ca", "cert", "key")},
            )
            client = HubClient(config.hub_url, token=config.token(), ca=config.hub_ca)
            log.info(
                "%s results of rapd3 %r, questions %s, storages %s",
                "dry run, writing nothing:" if args.dry_run else "copying",
                t.site,
                ", ".join(sorted(config.questions)),
                ", ".join(f"{s.name} at {s.root}" for s in config.storages.values()),
            )
            try:
                Copier(config, bus, Hub(client), state, dry_run=args.dry_run).run(stop)
            finally:
                client.close()
    except (ConfigError, OtherLog, OSError, ValueError, sqlite3.Error) as e:
        print(f"rapd3-necat: {e}", file=sys.stderr)
        return 2
    log.info("stopped")
    return 0


def _kept(config: CopierConfig) -> State | None:
    path = config.state / STATE
    if not path.exists():
        print(f"rapd3-necat: the copier has not run yet: no {path}", file=sys.stderr)
        return None
    return State(path)


def run_status(args: argparse.Namespace) -> int:
    """Exits 1 if any result was refused or given up."""
    config = _config(args)
    state = _kept(config) if config else None
    if state is None:
        return 2
    counts = state.counts()
    print(f"switched {'on' if config.enabled else 'off'}; events taken up to {state.seq}")
    print(", ".join(f"{n} {name}" for name, n in sorted(counts.items())) or "no results yet")
    for row in state.not_copied():
        print(f"{row['result_id']}  {row['state']}  {row['reason'] or 'not tried yet'}")
    return 1 if set(counts) - {"copied", "waiting"} else 0


def run_retry(args: argparse.Namespace) -> int:
    config = _config(args)
    state = _kept(config) if config else None
    if state is None:
        return 2
    print(f"{state.retry(args.results)} results will be tried again")
    return 0
