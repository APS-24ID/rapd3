"""`rapd3-necat sender follow` and `rapd3-necat sender check`."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rapd3_necat.sender import check as checking
from rapd3_necat.sender.config import ConfigError, load
from rapd3_necat.sender.entrylog import EntryLog
from rapd3_necat.sender.entrylog import read as read_log
from rapd3_necat.sender.follow import Follower, connect

log = logging.getLogger("rapd3_necat.sender")

# How far back the log is read at start-up for collections still open.
RECALL = timedelta(days=2)


def _moment(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def add_parser(commands: argparse._SubParsersAction) -> None:
    sender = commands.add_parser(
        "sender",
        help="follow the beamline's Redis streams, and send signals to rapd3 if [rapd3] is set",
    )
    sub = sender.add_subparsers(title="commands", metavar="COMMAND")
    sender.set_defaults(func=lambda _args: sender.print_help() or 0)

    follow = sub.add_parser(
        "follow",
        help="read the streams under the sender's own group and log each entry",
        description="Read the beamline's streams under the sender's own consumer group "
        "and log every entry with the signal it gives. With [rapd3] in the site file, each "
        "signal is sent to rapd3; without it, nothing is sent.",
    )
    follow.add_argument("--site", type=Path, required=True, help="the site file (TOML)")
    follow.set_defaults(func=run_follow)

    check = sub.add_parser(
        "check",
        help="compare the log with what the streams hold (reads only)",
        description="List entries the streams hold for a time window that are not in "
        "the log, show every consumer group on each stream, and count the signals "
        "that would have been sent. Exits 1 if any entry is missing.",
    )
    check.add_argument("--site", type=Path, required=True, help="the site file (TOML)")
    check.add_argument(
        "--since", type=_moment, help="start, ISO 8601, UTC unless given (default: a day ago)"
    )
    check.add_argument(
        "--until",
        type=_moment,
        help="end, ISO 8601 (default: a minute ago, so entries being read are left out)",
    )
    check.add_argument("--json", action="store_true", help="print the result as JSON")
    check.set_defaults(func=run_check)


def _config(args: argparse.Namespace):
    try:
        return load(args.site)
    except (ConfigError, OSError) as e:
        print(f"rapd3-necat: {e}", file=sys.stderr)
        return None


def run_follow(args: argparse.Namespace) -> int:
    config = _config(args)
    if config is None:
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    names = ", ".join(s.name for s in config.streams)
    target = None
    if config.rapd3 is not None:
        from rapd3.bus import prefix_for
        from rapd3.bus.redis_bus import RedisBus

        t = config.rapd3
        try:
            target = RedisBus(
                t.url,
                prefix=prefix_for(t.site),
                username=t.username,
                password=t.password(),
                ca=str(t.ca) if t.ca else None,
                sentinel_password=t.sentinel_password(),
                cert=str(t.cert) if t.cert else None,
                key=str(t.key) if t.key else None,
            )
        except (ConfigError, OSError, ValueError) as e:
            print(f"rapd3-necat: rapd3's Redis: {e}", file=sys.stderr)
            return 2
    log.info(
        "following %s as %s/%s; logging to %s; %s",
        names,
        config.group,
        config.consumer,
        config.log_directory,
        f"sending signals to rapd3 {config.rapd3.site!r}" if target else "sending nothing",
    )
    with EntryLog(config.log_directory) as entry_log:
        follower = Follower(connect(config), config, entry_log, target=target)
        now = datetime.now(UTC)
        follower.recall(read_log(config.log_directory, now - RECALL, now))
        if follower.memory:
            log.info("remembered %d collections still open in the log", len(follower.memory))
        follower.run(stop)
    log.info(
        "stopped after logging %d entries and sending %d signals",
        follower.entries_logged,
        follower.signals_sent,
    )
    return 0


def run_check(args: argparse.Namespace) -> int:
    config = _config(args)
    if config is None:
        return 2
    now = datetime.now(UTC)
    until = args.until or now - timedelta(minutes=1)
    since = args.since or until - timedelta(days=1)
    result = checking.check(connect(config), config, since, until)
    if args.json:
        print(json.dumps(result.as_dict(), indent=2, sort_keys=True))
    else:
        print(checking.table(result, config.group))
    return 1 if result.missing else 0
