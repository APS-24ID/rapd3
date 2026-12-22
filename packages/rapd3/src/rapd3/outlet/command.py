"""`rapd3 outlet`: run the outlet beside the hub until interrupted (ADR 0016)."""

import argparse
import logging
import os
import sys
import threading

from rapd3.bus import open_bus
from rapd3.hub.command import Place, _data, _logging, _redis_tls_options, _stop_on_signals
from rapd3.hub.store import DEFAULT_DATABASE, DEFAULT_URL, client_for, settings, without_password
from rapd3.outlet.outlet import STREAM_MAX, Outlet

log = logging.getLogger(__name__)

DEFAULT_TARGET = "rapd3_outlet"
RETRY_S = 5.0  # after an error, the outlet starts again from its state this much later


def add_parser(commands) -> None:
    outlet = commands.add_parser(
        "outlet",
        help="write rapd3's record for systems outside rapd3",
        description="Follow rapd3's database and write dataset, job, result-summary "
        "and dataset-summary records, and send each dataset summary on a Redis stream "
        "(ADRs 0016 and 0019). The records' shapes are a proposal, pending remote's developers.",
    )
    _data(outlet)
    outlet.add_argument(
        "--mongo",
        metavar="URL",
        help="the replica set that holds rapd3's record, the outlet's user in it; password "
        "as for `rapd3 start`. Default: as `rapd3 start` last used for --data",
    )
    outlet.add_argument(
        "--database", help="rapd3's database (default: as `rapd3 start` last used, else rapd3)"
    )
    outlet.add_argument(
        "--outlet-database",
        default=DEFAULT_TARGET,
        help=f"the outlet's own database, on the same replica set (default: {DEFAULT_TARGET})",
    )
    outlet.add_argument(
        "--summaries-database",
        metavar="NAME",
        help="keep the dataset summaries (collection rapd3_summaries) in this database of "
        "the same replica set, such as their reader's own; default: the outlet's",
    )
    outlet.add_argument(
        "--redis",
        metavar="URL",
        help="where summaries and the heartbeat go, as for `rapd3 start --redis`, the "
        "outlet's own user; default: the local message layer in --data",
    )
    _redis_tls_options(outlet)
    outlet.add_argument(
        "--hub-redis",
        metavar="URL",
        help="the hub's own message layer, if --redis is another: the heartbeat is set "
        "there too, so that the hub can show the outlet",
    )
    outlet.add_argument("--site", default="local", help="the installation's name")
    outlet.add_argument(
        "--stream-max",
        type=int,
        default=STREAM_MAX,
        help=f"about how many summaries the stream keeps (default: {STREAM_MAX})",
    )
    outlet.add_argument("--no-log-file", action="store_true", help="log to stderr alone")
    outlet.set_defaults(func=main_outlet)


def _database(args) -> tuple[str, str]:
    """rapd3's database, as given, else as `rapd3 start` wrote it down for --data."""
    kept = settings(args.data)
    url = args.mongo or kept.get("url") or os.environ.get("RAPD3_MONGO") or DEFAULT_URL
    database = (
        args.database
        or kept.get("database")
        or os.environ.get("RAPD3_MONGO_DATABASE")
        or DEFAULT_DATABASE
    )
    return url, database


def main_outlet(args: argparse.Namespace, stop: threading.Event | None = None) -> int:
    place = Place(args.data)
    _logging(None if args.no_log_file else place.data / "logs" / "outlet.log")
    url, source = _database(args)
    for option, given in (
        ("--outlet-database", args.outlet_database),
        ("--summaries-database", args.summaries_database),
    ):
        if given == source:
            print(f"rapd3 outlet: {option} must not be rapd3's own", file=sys.stderr)
            return 2
    try:
        bus = place.bus(args)
        hub_bus = None
        if args.hub_redis:
            hub_bus = open_bus(local=place.data / "bus.db", redis=args.hub_redis, site=args.site)
        client = client_for(url)
    except Exception as error:
        print(f"rapd3 outlet: {error}", file=sys.stderr)
        return 2
    stop = stop or _stop_on_signals()
    log.info(
        "outlet: following %s on %s into %s",
        source,
        without_password(url),
        args.outlet_database,
    )
    outlet = Outlet(
        client,
        source,
        args.outlet_database,
        bus,
        summaries=args.summaries_database,
        stream_max=args.stream_max,
        hub_bus=hub_bus,
    )
    try:
        while not stop.is_set():
            try:
                outlet.run(stop)
            except Exception:
                # Records already written are sent when it starts again.
                log.exception("outlet: stopped by an error; starting again in %.0f s", RETRY_S)
                stop.wait(RETRY_S)
    finally:
        client.close()
    return 0
