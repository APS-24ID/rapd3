"""`rapd3 start`, `rapd3 process` and `rapd3 worker start`: rapd3 on one machine.

Everything lives in one folder (`--data`, default `~/.local/share/rapd3`): the
hub's store, the local message layer and the results location. `rapd3 start`
runs the hub and one worker named `local`; `rapd3 process` records a dataset,
queues a job for it and prints each step as it arrives; `rapd3 worker start`
adds another worker on the same machine.

Until the hub has its HTTP interface, `rapd3 process` and `rapd3 worker start`
open the store themselves, which only works on the hub's own machine.
"""

import argparse
import logging
import os
import signal
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from rapd3.bus import LocalBus
from rapd3.hub.dispatch import Dispatcher
from rapd3.hub.hub import FINAL, BadSettings, Hub, NotFound
from rapd3.hub.store import open_store
from rapd3.runner.command import _setting
from rapd3.worker import Worker

DEFAULT_DATA = Path(os.environ.get("RAPD3_DATA", "~/.local/share/rapd3")).expanduser()
LOCK = "hub-lock"


class Place:
    """The folder a single-machine rapd3 keeps everything in."""

    def __init__(self, data: Path):
        self.data = data.expanduser().resolve()
        self.results = self.data / "results"
        self.results.mkdir(parents=True, exist_ok=True)

    def hub(self) -> Hub:
        return Hub(open_store(self.data / "store.db"))

    def bus(self) -> LocalBus:
        return LocalBus(self.data / "bus.db")


def _data(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATA,
        help=f"rapd3's folder on this machine (default: {DEFAULT_DATA}, or $RAPD3_DATA)",
    )


def _worker_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--takes", help="the pipelines it takes, comma-separated (default: every one installed)"
    )
    parser.add_argument(
        "--storage",
        action="append",
        default=[],
        metavar="NAME=MOUNT",
        help="a storage location it reads, and where (default: local=/)",
    )
    parser.add_argument("-j", "--threads", type=int, default=0, help="threads; 0 for all")
    parser.add_argument("--gpu", action="store_true", help="this machine has a GPU to use")
    parser.add_argument("--rank", type=int, default=5, help="lower is offered jobs first")


def add_parsers(commands, worker_commands) -> None:
    start = commands.add_parser(
        "start",
        help="run the hub and a worker on this machine",
        description="Run the hub and one worker, `local`, until interrupted.",
    )
    _data(start)
    _worker_options(start)
    start.add_argument("--no-worker", action="store_true", help="run the hub only")
    start.set_defaults(func=main_start)

    process = commands.add_parser(
        "process",
        help="process a dataset and follow it",
        description="Record a dataset, queue a job for it, and "
        "print its steps and result as they arrive.",
    )
    process.add_argument("master", type=Path, help="the dataset's NXmx master file")
    process.add_argument("--pipeline", default="mxi-reduce", help="default: mxi-reduce")
    process.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="a setting; may be repeated",
    )
    process.add_argument("--first", type=int, help="the first image")
    process.add_argument("--last", type=int, help="the last image")
    process.add_argument("--priority", type=int, default=0)
    process.add_argument("--no-follow", action="store_true", help="queue it and return")
    _data(process)
    process.set_defaults(func=main_process)

    worker = worker_commands.add_parser("start", help="run a worker on this machine")
    worker.add_argument("name")
    _data(worker)
    _worker_options(worker)
    worker.set_defaults(func=main_worker)


def _stop_on_signals() -> threading.Event:
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    return stop


def _make_worker(name: str, place: Place, bus: LocalBus, args) -> Worker:
    storage = dict(item.split("=", 1) for item in args.storage) or {"local": "/"}
    takes = args.takes.split(",") if args.takes else None
    return Worker(
        name,
        bus,
        results_root=place.results,
        takes=takes,
        storage=storage,
        threads=args.threads,
        gpu=args.gpu,
        rank=args.rank,
    )


def main_start(args: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    place = Place(args.data)
    hub, bus = place.hub(), place.bus()
    holder = bus.get_key(LOCK)
    if holder is not None:
        print(f"rapd3 start: a hub is already running on {place.data} ({holder})", file=sys.stderr)
        return 2
    me = f"pid {os.getpid()}"
    bus.set_key(LOCK, me, 15)
    dispatcher = Dispatcher(hub, bus, storages={"results": place.results})
    stop = _stop_on_signals()
    threads = [threading.Thread(target=dispatcher.serve, args=(stop,), daemon=True)]
    if not args.no_worker:
        hub.add_worker("local")
        worker = _make_worker("local", place, place.bus(), args)
        threads.append(threading.Thread(target=worker.serve, args=(stop,), daemon=True))
    for t in threads:
        t.start()
    print(f"rapd3 is running on {place.data}; stop with Ctrl-C", flush=True)
    while not stop.wait(5):
        bus.set_key(LOCK, me, 15)
    for t in threads:
        t.join(30)
    bus.delete_key(LOCK)
    return 0


def main_worker(args: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    place = Place(args.data)
    place.hub().add_worker(args.name)
    worker = _make_worker(args.name, place, place.bus(), args)
    worker.serve(_stop_on_signals())
    return 0


def main_process(args: argparse.Namespace) -> int:
    place = Place(args.data)
    hub = place.hub()
    master = args.master.expanduser().resolve()
    if not master.is_file():
        print(f"rapd3 process: no file {master}", file=sys.stderr)
        return 2
    try:
        settings = dict(_setting(t) for t in args.set)
        dataset, _ = hub.add_dataset(
            storage="local", key=str(master), first=args.first, last=args.last
        )
        job = hub.queue_job(
            pipeline=args.pipeline,
            dataset_id=dataset.id,
            settings=settings,
            priority=args.priority,
            requester={"kind": "person", "id": os.environ.get("USER", "cli")},
        )
    except (BadSettings, LookupError, NotFound, ValueError) as error:
        print(f"rapd3 process: {error}", file=sys.stderr)
        return 2
    print(
        f"job {job.id} queued: {args.pipeline} on {master.name} (dataset {dataset.id})", flush=True
    )
    if args.no_follow:
        return 0
    return follow(hub, job.id)


def follow(hub: Hub, job_id: str, *, poll_s: float = 0.25, out=sys.stdout) -> int:
    """Print the job's events as they are recorded, until it ends."""
    seq = 0
    while True:
        for event in hub.events_after(seq):
            seq = event["seq"]
            if event.get("job_id") != job_id:
                continue
            print(describe_event(event), file=out, flush=True)
            if event["kind"] == "job.finished" or (
                event["kind"] == "job.lost" and not event["requeued"]
            ):
                job = hub.job(job_id)
                return 0 if job.state in ("succeeded", "negative") else 1
        if hub.job(job_id).state in FINAL:
            return 0 if hub.job(job_id).state in ("succeeded", "negative") else 1
        time.sleep(poll_s)


def describe_event(event: dict) -> str:
    at = datetime.fromisoformat(event["at"]).astimezone().strftime("%H:%M:%S")
    match event["kind"]:
        case "job.queued":
            return f"{at}  queued"
        case "job.started":
            return f"{at}  started on {event['worker']} (attempt {event['attempt']})"
        case "job.step":
            figures = _figures(event.get("summary_partial") or {})
            return f"{at}  {event['step']} done" + (f": {figures}" if figures else "")
        case "job.lost":
            again = "queued again" if event["requeued"] else "ended"
            return f"{at}  lost ({event['reason']}); {again}"
        case "job.finished":
            line = f"{at}  {event['outcome']}"
            if event.get("summary"):
                summary = event["summary"]
                if summary.get("negative"):
                    n = summary["negative"]
                    return f"{line}: {n['reason']}: {n['message']}"
                return f"{line}: {_figures(summary)}\n          result {event['result_id']}"
            if event.get("reason"):
                return f"{line} at {event.get('step') or '?'}: {event['reason']}"
            return line
        case kind:
            return f"{at}  {kind}"


def _figures(summary: dict) -> str:
    """The few figures a person looks at first, from a reduce summary so far."""
    parts = []
    cs = summary.get("cell_symmetry") or {}
    if cs.get("space_group"):
        parts.append(cs["space_group"]["symbol"])
    if cs.get("cell"):
        c = cs["cell"]
        parts.append(" ".join(f"{c[k]['value']:.2f}" for k in ("a", "b", "c")))
    resolution = summary.get("resolution") or {}
    if resolution.get("d_high"):
        parts.append(f"{resolution['d_high']:.2f} Å")
    overall = (summary.get("statistics") or {}).get("overall") or {}
    if overall.get("percent_possible") is not None:
        parts.append(f"{overall['percent_possible']:.1f}% complete")
    if overall.get("cc_half") is not None:
        parts.append(f"CC½ {overall['cc_half']:.3f}")
    processing = summary.get("processing") or {}
    if not parts and processing.get("fraction_indexed") is not None:
        parts.append(f"{processing['fraction_indexed']:.0%} indexed")
    return ", ".join(parts)
