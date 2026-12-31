"""`rapd3 start`, `rapd3 process` and `rapd3 worker start`: rapd3 on one machine.

Everything lives in one folder (`--data`, default `~/.local/share/rapd3`): the
local message layer, the results location, and `store.json`, which names the
MongoDB database the hub keeps its record in (ADR 0015). `rapd3 start`
runs the hub and one worker named `local`; `rapd3 process` records a dataset,
queues a job for it and prints each step as it arrives; `rapd3 worker start`
adds another worker on the same machine.

The hub listens on 127.0.0.1, and writes its address to `hub.json` in the
folder, where `rapd3 process` and `rapd3 worker start` find it. Only with
sign-in (`--sign-in FILE`, sign_in.py) may it also listen on another address
(`--listen`), over HTTPS (decision 36, as amended 2026-12-20); then the command
line on this machine sends the key the hub writes to `hub.key` in the folder.
Workers still share the hub's local message layer, so they run on the same
machine until the Redis back end (M3).
"""

import argparse
import json
import logging
import os
import signal
import socket
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx

from rapd3.bus import Bus, open_bus
from rapd3.bus.address import parse as parse_address
from rapd3.bus.redis_bus import (
    RedisBus,
    WorkerUserNotPrepared,
    missing_users,
    new_worker_password,
    prepare_worker,
    remove_acl,
    secret_hash,
    setup_text,
    worker_user,
)
from rapd3.hub import connector_command, samples_command
from rapd3.hub.api import make_app, make_worker_app
from rapd3.hub.client import HubClient, HubError
from rapd3.hub.dispatch import Dispatcher
from rapd3.hub.files import PROJECTS
from rapd3.hub.hub import Hub
from rapd3.hub.infrastructure import Infrastructure
from rapd3.hub.store import LockLost, StoreError, open_store, remember
from rapd3.hub.structures import Structures
from rapd3.ids import new_id
from rapd3.outlet.outlet import BEAT as OUTLET_BEAT
from rapd3.planner import RuleOptionsError, read_options, start_planner
from rapd3.runner.command import _setting
from rapd3.worker import Worker

DEFAULT_DATA = Path(os.environ.get("RAPD3_DATA", "~/.local/share/rapd3")).expanduser()
LOCK = "hub-lock"
DEFAULT_PORT = 8730


class Place:
    """The folder a single-machine rapd3 keeps everything in."""

    def __init__(self, data: Path):
        self.data = data.expanduser().resolve()
        self.results = self.data / "results"
        self.results.mkdir(parents=True, exist_ok=True)
        self.files = self.data / "files"
        self.projects = self.data / PROJECTS
        self.address = self.data / "hub.json"
        self.key = self.data / "hub.key"  # this machine's key, when sign-in is on

    def project_id(self) -> str:
        """This machine's own project, until projects are records (M2): made once, kept."""
        path = self.data / "project.id"
        if not path.exists():
            path.write_text(new_id() + "\n")
        return path.read_text().strip()

    def hub_url(self) -> str | None:
        """The address of the hub running on this folder, if one is."""
        if not self.address.exists():
            return None
        return json.loads(self.address.read_text())["url"]

    def hub(self, args=None, project_id: str | None = None) -> Hub:
        """The hub on this folder's database: as given to `rapd3 start`, else as
        written down in `store.json`, else MongoDB on this machine."""
        url, database = remember(
            self.data, getattr(args, "mongo", None), getattr(args, "database", None)
        )
        return Hub(open_store(url, database), project_id=project_id)

    def bus(self, args=None, **credentials):
        """The message layer: Redis if `--redis` is given, else the local one."""
        return open_bus(
            local=self.data / "bus.db",
            redis=getattr(args, "redis", None),
            site=getattr(args, "site", None) or "local",
            ca=getattr(args, "redis_ca", None),
            cert=getattr(args, "redis_cert", None),
            key=getattr(args, "redis_key", None),
            **credentials,
        )


FREE_SET_HELP = (
    "the reflections the model was refined against (MTZ or mmCIF), whose free-R flags "
    "DIMPLE copies and extends; without it, the reduction's own"
)


def _model_options(parser: argparse.ArgumentParser, text: str, *, required=False) -> None:
    parser.add_argument("--model", type=Path, required=required, help=text)
    parser.add_argument("--free-set", type=Path, help=FREE_SET_HELP)
    if not required:
        return
    parser.add_argument(
        "--project",
        help="the project to keep the model in (default: this machine's own, until "
        "projects are records)",
    )
    parser.add_argument(
        "--set-dimple",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="a dimple-refine setting; may be repeated",
    )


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
    parser.add_argument(
        "--min-priority",
        type=int,
        help="take only jobs of this priority and above, as 0 to be kept from the "
        "integrations run for comparison (default: any)",
    )


def add_parsers(commands, worker_commands) -> None:
    start = commands.add_parser(
        "start",
        help="run the hub and a worker on this machine",
        description="Run the hub and one worker, `local`, until interrupted.",
    )
    _data(start)
    _worker_options(start)
    start.add_argument("--no-worker", action="store_true", help="run the hub only")
    start.add_argument(
        "--redis",
        metavar="URL",
        help="carry messages through Redis, for workers on other machines: "
        "redis://USER@HOST:PORT/DB, or through Sentinel "
        "redis+sentinel://USER@S1:26379,S2:26379,S3:26379/MASTER/DB (rediss:// and "
        "rediss+sentinel:// for TLS), the password in ~/.config/rapd3/redis-USER.password "
        "(mode 600) or $RAPD3_REDIS_PASSWORD. Default: a file in --data, for this machine alone",
    )
    start.add_argument(
        "--redis-for-workers",
        metavar="URL",
        help="the Redis address workers are told (default: --redis without its user)",
    )
    _redis_tls_options(start)
    start.add_argument(
        "--mongo",
        metavar="URL",
        help="the MongoDB replica set that holds rapd3's record: "
        "mongodb://USER@HOST:PORT/?replicaSet=NAME, the password in "
        "~/.config/rapd3/mongo-USER.password (mode 600) or $RAPD3_MONGO_PASSWORD. "
        "Default: as last given for --data, else $RAPD3_MONGO, else "
        "mongodb://127.0.0.1:27017/?replicaSet=rs0",
    )
    start.add_argument(
        "--database",
        help="the database's name (default: as last given for --data, else rapd3)",
    )
    start.add_argument(
        "--workers-listen",
        metavar="HOST:PORT",
        help="also serve what workers on other machines need (joining, and their "
        "job's files), and only that, over HTTPS on this address, e.g. 0.0.0.0:8731; "
        "everything else stays on localhost until sign-in",
    )
    start.add_argument(
        "--sign-in",
        type=Path,
        metavar="FILE",
        help="switch on signing in through an OpenID Connect provider, as FILE (TOML) "
        "says: issuer, client_id, allow (the subjects who may sign in), public_url. "
        "The client secret is in ~/.config/rapd3/oidc-CLIENT_ID.secret (mode 600) or "
        "$RAPD3_OIDC_CLIENT_SECRET",
    )
    start.add_argument(
        "--listen",
        metavar="HOST:PORT",
        help="with --sign-in, also serve everything over HTTPS on this address, e.g. "
        "0.0.0.0:8443, for browsers on other machines; public_url must be its address",
    )
    start.add_argument(
        "--tls-cert",
        type=Path,
        metavar="FILE",
        help="the certificate (PEM) of --listen and --workers-listen",
    )
    start.add_argument("--tls-key", type=Path, metavar="FILE", help="its private key (PEM)")
    start.add_argument(
        "--site",
        default="local",
        help="the installation's name, in every Redis key: rapd3:SITE: (default: local)",
    )
    start.add_argument(
        "--hold",
        type=_hold,
        action="append",
        default=[],
        metavar="PIPELINE=SECONDS",
        help="hold an important job up to SECONDS for the best-ranked worker; may be repeated",
    )
    start.add_argument(
        "--without-rule",
        action="append",
        default=[],
        metavar="NAME",
        help="do not run this planner rule (such as dimple-after-reduce, or "
        "compare-integrations); may be repeated",
    )
    start.add_argument(
        "--rule-options",
        type=Path,
        metavar="FILE",
        help="the site's options for the planner rules: TOML, a table for each rule by name",
    )
    start.add_argument(
        "--find-structures",
        action="store_true",
        help="look for known structures in the PDB: keep a table of its cells, renewed "
        "weekly, and fetch the entries that match a crystal's (needs the internet)",
    )
    start.add_argument(
        "--hold-priority",
        type=int,
        default=0,
        help="the priority from which jobs are held (default: 0, all)",
    )
    start.add_argument(
        "--no-log-file",
        action="store_true",
        help="log to the terminal only, not to logs/hub.log in --data",
    )
    start.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"the port on 127.0.0.1 it listens on (default: {DEFAULT_PORT})",
    )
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
    process.add_argument("--hub", help="the hub's address (default: the one running on --data)")
    _model_options(
        process,
        "keep this model (PDB or mmCIF) in the project first, so that DIMPLE places it in "
        "this and every later dataset",
    )
    _data(process)
    process.set_defaults(func=main_process)

    refine = commands.add_parser(
        "refine",
        help="place a model in a reduction's merged data with DIMPLE",
        description="Queue dimple-refine on the merged data of a reduction job, which may "
        "still be running, with a model kept as a project file, and follow it.",
    )
    refine.add_argument("job", help="the reduction job (or its result) whose merged data to use")
    _model_options(refine, "the model, PDB or mmCIF", required=True)
    refine.add_argument("--priority", type=int, default=0)
    refine.add_argument("--no-follow", action="store_true", help="queue it and return")
    refine.add_argument("--hub", help="the hub's address (default: the one running on --data)")
    _data(refine)
    refine.set_defaults(func=main_refine)

    redis_command = commands.add_parser(
        "redis",
        help="what to run once in Redis before rapd3 uses it",
        description="Print the redis-cli commands that set up a Redis for rapd3: "
        "persistence, and the hub's user with its access rules. Run them as an admin.",
    )
    redis_command.add_argument("--site", default="local", help="the installation's name")
    redis_command.add_argument("--user", default="rapd3-hub", help="the hub's Redis user")
    redis_command.add_argument(
        "--sender",
        action="append",
        default=[],
        metavar="USER",
        help="also a sender's Redis user, which may only add signals (repeatable)",
    )
    redis_command.set_defaults(
        func=lambda a: print(setup_text(a.site, a.user, a.sender), end="") or 0
    )

    pool = commands.add_parser("pool", help="the workers: add one on another machine, remove one")
    pool_commands = pool.add_subparsers(dest="pool_command", required=True)
    pool_add = pool_commands.add_parser(
        "add-worker",
        help="a one-time token by which a worker joins from its own machine",
        description="Print a one-time token, good for 24 hours, and the command that "
        "starts the worker on its own machine with it.",
    )
    pool_remove = pool_commands.add_parser("remove-worker", help="remove a worker")
    for sub in (pool_add, pool_remove):
        sub.add_argument("name")
        sub.add_argument("--hub", help="the hub's address (default: the one running on --data)")
        _data(sub)
    pool_add.set_defaults(func=main_pool_add)
    pool_remove.set_defaults(func=main_pool_remove)

    project = commands.add_parser(
        "project",
        help="the files of this machine's project: models and reference free sets",
        description="While a project holds a model, DIMPLE places it in every dataset's "
        "standard reduction (the rule dimple-after-reduce): the newest model, with the "
        "newest free set kept for it.",
    )
    project_commands = project.add_subparsers(dest="project_command", required=True)
    add = project_commands.add_parser("add", help="keep a file in the project")
    add.add_argument("file", type=Path)
    add.add_argument("--kind", choices=("model", "free_set", "sequence", "other"), default="model")
    add.add_argument("--for", dest="goes_with", metavar="MODEL", help="the model a free set is for")
    listed = project_commands.add_parser("files", help="list the project's files")
    for sub in (add, listed):
        sub.add_argument("--project", help="default: this machine's own")
        sub.add_argument("--hub", help="the hub's address (default: the one running on --data)")
        _data(sub)
    add.set_defaults(func=main_project_add)
    listed.set_defaults(func=main_project_files)

    connector_command.add_parser(
        commands, _data, lambda args, name: _client(args, Place(args.data), name)
    )
    samples_command.add_parser(
        commands, _data, lambda args, name: _client(args, Place(args.data), name)
    )

    worker = worker_commands.add_parser("start", help="run a worker on this machine")
    worker.add_argument("name")
    _data(worker)
    _worker_options(worker)
    worker.add_argument(
        "--hub",
        help="the hub's address (default: the one running on --data); for a worker on "
        "another machine, the hub's workers' address, https://HUB:8731",
    )
    worker.add_argument(
        "--join",
        metavar="TOKEN",
        help="join from this machine with the one-time token from `rapd3 pool add-worker`; "
        "what the hub gives is kept in ~/.config/rapd3/worker-NAME.json for later starts",
    )
    worker.add_argument(
        "--ca",
        metavar="FILE",
        help="the certificate authority to check the hub's and Redis's certificates against",
    )
    _redis_tls_options(
        worker,
        ca_help="the certificate authority to check Redis's (and the Sentinels') "
        "certificates against, if not --ca's; kept with what joining gives",
    )
    worker.add_argument(
        "--upload",
        action="store_true",
        help="send result files to the hub over HTTP, as a worker that "
        "cannot write to the results location does",
    )
    worker.set_defaults(func=main_worker)


def _redis_tls_options(parser, ca_help: str | None = None) -> None:
    """TLS to Redis, used only when the address is rediss:// or rediss+sentinel://, or
    asks for TLS to the Sentinels: turning it on is a matter of settings."""
    parser.add_argument(
        "--redis-ca",
        metavar="FILE",
        help=ca_help
        or "the certificate authority to check Redis's (and the Sentinels') certificates "
        "against, with rediss:// or rediss+sentinel://",
    )
    parser.add_argument(
        "--redis-cert",
        metavar="FILE",
        help="this machine's own certificate (PEM), for a Redis that asks clients for one",
    )
    parser.add_argument(
        "--redis-key", metavar="FILE", help="its private key (PEM), if not in --redis-cert"
    )


def _hold(text: str) -> tuple[str, float]:
    name, sep, seconds = text.partition("=")
    try:
        if not sep or not name:
            raise ValueError
        return name, float(seconds)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not PIPELINE=SECONDS") from None


def _stop_on_signals() -> threading.Event:
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    return stop


def _make_worker(
    name: str,
    place: Place,
    bus: Bus,
    args,
    upload_to: HubClient | None = None,
    fetch_from: HubClient | None = None,
) -> Worker:
    storage = dict(item.split("=", 1) for item in args.storage) or {
        "local": "/",
        PROJECTS: str(place.projects),
    }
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
        min_priority=args.min_priority,
        upload_to=upload_to,
        fetch_from=fetch_from,
    )


def _serve_http(app, port: int, host: str = "127.0.0.1", tls: tuple | None = None) -> tuple:
    import uvicorn

    keys = {"ssl_certfile": str(tls[0]), "ssl_keyfile": str(tls[1])} if tls else {}
    config = uvicorn.Config(app, host=host, port=port, log_level="warning", **keys)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    if not server.started:
        raise OSError(f"the hub could not listen on {host}:{port}")
    return thread, server


def _logging(log_file: Path | None) -> None:
    """To the terminal, and to a file that rotates at 10 MB, five kept."""
    from logging.handlers import RotatingFileHandler

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(log_file, maxBytes=10_000_000, backupCount=5))
    logging.basicConfig(
        level=logging.INFO,
        handlers=handlers,
        force=True,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for quiet in ("pymongo", "httpx"):
        logging.getLogger(quiet).setLevel(logging.WARNING)


def _holder_alive(holder: str) -> bool:
    """Whether the hub holding the lock is still running: asked of the process if it
    is on this machine; one on another machine is trusted while its lock lasts."""
    pid, _, host = holder.removeprefix("pid ").partition(" on ")
    if host and host != socket.gethostname():
        return True
    try:
        os.kill(int(pid), 0)
    except (ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True
    return True


def _take_store_lock(store, me: str) -> bool:
    """Take the hub's lock in the database: free, lapsed, or held by a hub on this
    machine that has stopped."""
    if store.take_lock(me):
        return True
    holder = store.lock_holder()
    if holder is not None and not _holder_alive(holder):
        logging.getLogger(__name__).warning(
            "taking over the database's lock from %s, which has stopped", holder
        )
        return store.take_lock(me, stopped=holder)
    return False


def _sign_in_settings(args) -> tuple[object | None, str | None]:
    """The sign-in settings, or why `rapd3 start` cannot go on."""
    if args.listen and not args.sign_in:
        return None, "--listen needs --sign-in: without it the hub stays on this machine"
    if (args.workers_listen or args.listen) and not (args.tls_cert and args.tls_key):
        return None, "other addresses are served over HTTPS only: give --tls-cert and --tls-key"
    if not args.sign_in:
        return None, None
    from rapd3.hub.sign_in import BadSignInSettings, load_settings

    try:
        settings = load_settings(args.sign_in, port=args.port)
    except (BadSignInSettings, PermissionError) as error:
        return None, f"--sign-in: {error}"
    if args.listen and not settings.secure:
        return None, "--sign-in: with --listen, public_url must be the https:// address people use"
    return settings, None


def main_start(args: argparse.Namespace) -> int:
    settings, refused = _sign_in_settings(args)
    if refused:
        print(f"rapd3 start: {refused}", file=sys.stderr)
        return 2
    try:
        rule_options = read_options(args.rule_options) if args.rule_options else None
    except RuleOptionsError as error:
        print(f"rapd3 start: --rule-options: {error}", file=sys.stderr)
        return 2
    place = Place(args.data)
    _logging(None if args.no_log_file else place.data / "logs" / "hub.log")
    try:
        bus = place.bus(args)
        holder = bus.get_key(LOCK)
    except Exception as error:  # an unreachable Redis, a refused password, a loose file
        print(f"rapd3 start: the message layer: {error}", file=sys.stderr)
        return 2
    where = args.redis or place.data
    if holder is not None and _holder_alive(holder):
        print(f"rapd3 start: a hub is already running on {where} ({holder})", file=sys.stderr)
        return 2
    if holder is not None:
        logging.getLogger(__name__).warning("taking over the lock of %s, which has stopped", holder)
    me = f"pid {os.getpid()} on {socket.gethostname()}"
    try:
        hub = place.hub(args, project_id=place.project_id())
        hub.store.claim(place.project_id())
        if not _take_store_lock(hub.store, me):
            print(
                f"rapd3 start: a hub is already running on database {hub.store.name} "
                f"({hub.store.lock_holder()})",
                file=sys.stderr,
            )
            hub.store.close()
            return 2
    except (StoreError, PermissionError) as error:
        print(f"rapd3 start: the database: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # MongoDB unreachable, or not a replica set
        print(f"rapd3 start: the database: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    bus.set_key(LOCK, me, 15)
    if args.find_structures:
        hub.structures = Structures(hub, folder=place.data / "pdb", projects=place.projects)
    planner = start_planner(hub, without=args.without_rule, options=rule_options)
    logging.getLogger(__name__).info(
        "planner rules: %s", ", ".join(r.name for r, _ in planner.rules) or "none"
    )
    storages = {"results": place.results, PROJECTS: place.projects}
    sign_in = local_key = None
    if settings is not None:
        from rapd3.hub.sign_in import SignIn, new_local_key

        sign_in = SignIn(settings, hub.store.db)
        sign_in.prepare()
        local_key = new_local_key(place.key)
        logging.getLogger(__name__).info(
            "sign-in through %s, %d allowed, back at %s",
            settings.issuer,
            len(settings.allow),
            settings.redirect_uri,
        )
    app_options = {
        "storages": storages,
        "files_root": place.files,
        "worker_bus": _worker_bus(bus, args, hub),
        "prepare_worker": _prepare_worker(bus, hub),
        "forget_worker": _forget_worker(bus),
    }
    holds = dict(args.hold)
    dispatcher = Dispatcher(
        hub,
        bus,
        storages=storages,
        files_root=place.files,
        holds=holds,
        hold_priority=args.hold_priority,
    )
    app = make_app(
        hub,
        sign_in=sign_in,
        local_key=local_key,
        outlet_beat=lambda: bus.get_key(OUTLET_BEAT),
        infrastructure=Infrastructure(
            hub,
            bus,
            site=args.site,
            folder=place.data,
            rules=[r.name for r, _ in planner.rules],
            workers_at=args.workers_listen,
        ),
        **app_options,
    )
    try:
        http, server = _serve_http(app, args.port)
    except OSError as error:
        bus.delete_key(LOCK)
        hub.store.release_lock()
        print(f"rapd3 start: {error}", file=sys.stderr)
        return 2
    if args.workers_listen:
        host, _, port = args.workers_listen.rpartition(":")
        try:
            _serve_http(
                make_worker_app(hub, **app_options),
                int(port),
                host or "0.0.0.0",
                (args.tls_cert, args.tls_key),
            )
        except (OSError, ValueError) as error:
            server.should_exit = True
            bus.delete_key(LOCK)
            hub.store.release_lock()
            print(f"rapd3 start: workers' address: {error}", file=sys.stderr)
            return 2
        logging.getLogger(__name__).info(
            "workers on other machines reach the hub at https://%s", args.workers_listen
        )
    if args.listen:
        host, _, port = args.listen.rpartition(":")
        try:
            _serve_http(app, int(port), host or "0.0.0.0", (args.tls_cert, args.tls_key))
        except (OSError, ValueError) as error:
            server.should_exit = True
            bus.delete_key(LOCK)
            hub.store.release_lock()
            print(f"rapd3 start: --listen: {error}", file=sys.stderr)
            return 2
        logging.getLogger(__name__).info("people reach the hub at %s", settings.public_url)
    url = f"http://127.0.0.1:{args.port}"
    place.address.write_text(json.dumps({"url": url, "pid": os.getpid()}) + "\n")
    stop = _stop_on_signals()
    threads = [threading.Thread(target=dispatcher.serve, args=(stop,), daemon=True)]
    if hub.structures is not None:
        threads.append(threading.Thread(target=hub.structures.serve, args=(stop,), daemon=True))
    if not args.no_worker:
        hub.add_worker("local")
        # The hub's own worker, in its process, shares the hub's connection and user.
        worker = _make_worker("local", place, bus, args)
        threads.append(threading.Thread(target=worker.serve, args=(stop,), daemon=True))
    for t in threads:
        t.start()
    print(f"rapd3 is running on {place.data}, at {url}; stop with Ctrl-C", flush=True)
    redis_run = bus.run_id() if isinstance(bus, RedisBus) else None
    users = UserCheck(bus, hub) if isinstance(bus, RedisBus) else None
    while not stop.wait(5):
        _renew_bus_lock(bus, me)
        try:
            hub.store.renew_lock()
        except LockLost as error:
            logging.getLogger(__name__).error("stopping: %s", error)
            stop.set()
            break
        except Exception:  # the database unreachable for a moment; the lease decides
            logging.getLogger(__name__).exception("could not renew the hub's lock")
        if isinstance(bus, RedisBus):
            run = _watch_redis(bus, hub, dispatcher, redis_run)
            if run != redis_run:
                users.due = 0.0  # another master: check its users now
            redis_run = run
            users.check()
    for t in threads:
        t.join(30)
    server.should_exit = True
    http.join(10)
    place.address.unlink(missing_ok=True)
    place.key.unlink(missing_ok=True)
    try:
        bus.delete_key(LOCK)
    except Exception:  # the message layer is away: its lock times out by itself
        logging.getLogger(__name__).warning("could not give up the lock in the message layer")
    hub.store.release_lock()
    hub.store.close()
    return 0


def _renew_bus_lock(bus, me: str) -> bool:
    """Renew the hub's lock in the message layer; whether it could. The message layer
    away for longer than its own retries must not stop the hub: the database holds the
    lock that decides, and the hub renews this one as soon as it can again."""
    try:
        bus.set_key(LOCK, me, 15)
    except Exception:
        logging.getLogger(__name__).exception("could not renew the lock in the message layer")
        return False
    return True


def _client(args, place: Place, name: str) -> HubClient | None:
    url = args.hub or place.hub_url()
    if url is None:
        print(
            f"rapd3 {name}: no hub is running on {place.data}; start one with "
            "`rapd3 start`, or give --hub",
            file=sys.stderr,
        )
        return None
    from rapd3.hub.sign_in import read_local_key

    # this machine's key, for a hub with sign-in; only for the hub on this folder
    key = None if args.hub else read_local_key(place.key)
    return HubClient(url, token=key)


def _worker_bus(bus, args, hub):
    """What a worker is told of the message layer as it joins: on Redis, its own user,
    limited to its own streams and key (ADR 0014), the password made for it when it was
    added (`_prepare_worker`), and where to find Redis."""

    def tell(name: str) -> dict:
        if not isinstance(bus, RedisBus):
            return {"kind": "local"}
        password = _take_pending(bus, name)
        if password is None:
            raise WorkerUserNotPrepared(
                f"no Redis password is waiting for worker {name}: run `rapd3 pool add-worker "
                f"{name}`, have its user made on every Redis server, and join with the new token"
            )
        url = args.redis_for_workers or parse_address(args.redis).without_user().url()
        told = {
            "kind": "redis",
            "url": url,
            "site": args.site,
            "user": worker_user(bus.prefix, name),
            "password": password,
        }
        if bus._sentinel_password:
            told["sentinel_password"] = bus._sentinel_password
        return told

    return tell


def _pending(bus, name: str) -> Path:
    """Where a worker's new Redis password waits, on the hub's machine, until it joins."""
    from rapd3 import bus as bus_module

    return bus_module.CREDENTIALS / f"redis-{worker_user(bus.prefix, name)}.pending"


def _take_pending(bus, name: str) -> str | None:
    path = _pending(bus, name)
    if not path.exists():
        return None
    password = _read_secret_text(path)
    path.unlink()
    return password


def _prepare_worker(bus, hub):
    """As a worker is added on Redis: a new password for its user, kept on the hub's
    machine until the worker joins, with only its hash in the store; its consumer
    groups; and the commands that make its user, for an administrator to run on every
    server (decision 39, amended: the hub makes no users)."""

    def prepare(name: str) -> dict:
        if not isinstance(bus, RedisBus):
            return {}
        password = new_worker_password()
        digest = secret_hash(password)
        commands = prepare_worker(bus, name, digest)
        _keep_text(_pending(bus, name), password)
        hub.set_bus_secret(name, digest)
        return {
            "redis": {"user": worker_user(bus.prefix, name), "commands": commands} | _where(bus)
        }

    return prepare


def _where(bus) -> dict:
    """The servers an administrator makes users on, as far as the hub can tell."""
    try:
        return {"servers": [f"{h}:{p}" for h, p in bus.servers()]}
    except Exception as error:
        return {"servers": [], "servers_unknown": str(error)}


def _watch_redis(bus, hub, dispatcher, last: str | None) -> str | None:
    """Every 5 s: if Redis has restarted, or failed over to another server, give
    workers time to beat again before any job is judged lost."""
    try:
        run = bus.run_id()
    except Exception:
        logging.getLogger(__name__).exception("could not ask Redis how it is")
        return last
    if last is not None and run != last:
        logging.getLogger(__name__).warning(
            "Redis restarted or failed over; workers have one expiry to beat"
        )
        dispatcher.forgive()
    return run


class UserCheck:
    """Whether every Redis server knows every worker's user: warned of when it changes,
    and hourly while it lasts. The hub no longer makes users (decision 39, amended); a
    user missing on a replica would lock its worker out after a failover."""

    def __init__(self, bus, hub, *, every_s: float = 60.0, repeat_s: float = 3600.0, clock=None):
        self.bus, self.hub, self.every_s, self.repeat_s = bus, hub, every_s, repeat_s
        self.clock = clock or time.monotonic
        self.due, self.last, self.said = 0.0, None, 0.0

    def check(self) -> dict | None:
        now = self.clock()
        if now < self.due:
            return None
        self.due = now + self.every_s
        workers = [w.name for w in self.hub.workers() if w.bus_secret_hash]
        found = missing_users(self.bus, workers) if workers else {}
        problems = {where: lack for where, lack in found.items() if lack}
        if problems and (problems != self.last or now - self.said >= self.repeat_s):
            self.said = now
            for where, lack in sorted(problems.items()):
                if isinstance(lack, str):
                    logging.getLogger(__name__).warning("Redis server %s: %s", where, lack)
                else:
                    logging.getLogger(__name__).warning(
                        "Redis server %s does not know the users of these workers: %s; run "
                        "the commands `rapd3 pool add-worker` printed for them on it",
                        where,
                        ", ".join(lack),
                    )
        elif not problems and self.last:
            logging.getLogger(__name__).info("every Redis server knows every worker's user")
        self.last = problems
        return problems


def _forget_worker(bus):
    """As a worker is removed: the commands that delete its user, for an administrator
    to run on every server, and any password still waiting for it."""

    def forget(name: str) -> dict:
        if not isinstance(bus, RedisBus):
            return {}
        _pending(bus, name).unlink(missing_ok=True)
        return {
            "redis": {
                "user": worker_user(bus.prefix, name),
                "commands": remove_acl(bus.prefix, name),
            }
            | _where(bus)
        }

    return forget


def _credentials(told: dict) -> dict:
    return {"username": told["user"], "password": told["password"]}


def main_worker(args: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    try:
        worker = connect_worker(args)
    except (HubError, httpx.HTTPError, OSError, ValueError) as error:
        print(f"rapd3 worker start: {error}", file=sys.stderr)
        return 2
    worker.serve(_stop_on_signals())
    return 0


def worker_credentials(name: str) -> Path:
    from rapd3 import bus as bus_module

    return bus_module.CREDENTIALS / f"worker-{name}.json"


def connect_worker(args: argparse.Namespace) -> Worker:
    """A worker, connected: joined with a one-time token (`--join`), started again
    from the credentials kept when it joined, or added by the hub on this machine."""
    place = Place(args.data)
    kept = worker_credentials(args.name)
    if args.join:
        if not args.hub:
            raise ValueError("--join needs --hub, the hub's workers' address")
        joined = HubClient(args.hub, ca=args.ca).join(args.join)
        if joined["name"] != args.name:
            raise ValueError(f"that token is for worker {joined['name']}, not {args.name}")
        given = {"hub": args.hub, "ca": args.ca, "token": joined["token"], "bus": joined["bus"]}
        given["redis_tls"] = _redis_tls(args, {})
        _keep_secret(kept, given)
        logging.getLogger(__name__).info("joined %s; credentials kept in %s", args.hub, kept)
    elif kept.exists() and (args.hub is None or args.hub == json.loads(kept.read_text())["hub"]):
        given = _read_secret(kept)
    else:
        client = _client(args, place, "worker start")
        if client is None:
            raise ValueError("no hub to join")
        added = client.add_worker(args.name)
        given = {"hub": client.url, "ca": args.ca, "token": added["token"], "bus": added["bus"]}
    told = given["bus"] or {"kind": "local"}
    ca = args.ca or given.get("ca")
    if told["kind"] == "redis":
        tls = _redis_tls(args, given.get("redis_tls") or {})
        bus = open_bus(
            local=place.data / "bus.db",
            redis=told["url"],
            site=told["site"],
            ca=tls.get("ca") or ca,
            cert=tls.get("cert"),
            key=tls.get("key"),
            sentinel_password=told.get("sentinel_password"),
            **_credentials(told),
        )
    else:
        bus = place.bus()
    own = HubClient(given["hub"], token=given["token"], ca=ca)
    return _make_worker(
        args.name,
        place,
        bus,
        args,
        upload_to=own if args.upload else None,
        fetch_from=own,
    )


def _redis_tls(args, kept: dict) -> dict:
    """A worker's TLS files for Redis: those given now, else those kept when it joined."""
    given = {
        "ca": getattr(args, "redis_ca", None),
        "cert": getattr(args, "redis_cert", None),
        "key": getattr(args, "redis_key", None),
    }
    return {k: str(v) for k, v in (kept | {k: v for k, v in given.items() if v}).items() if v}


def _keep_secret(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(value, f, indent=2)
    path.chmod(0o600)


def _read_secret(path: Path) -> dict:
    return json.loads(_read_secret_text(path))


def _read_secret_text(path: Path) -> str:
    import stat

    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise PermissionError(f"{path} must be readable by its owner alone (chmod 600)")
    return path.read_text()


def _keep_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    path.chmod(0o600)


def main_pool_add(args: argparse.Namespace) -> int:
    place = Place(args.data)
    client = _client(args, place, "pool add-worker")
    if client is None:
        return 2
    try:
        given = client.join_token(args.name)
    except (HubError, httpx.HTTPError) as error:
        print(f"rapd3 pool add-worker: {error}", file=sys.stderr)
        return 2
    print(f"worker {args.name}: a one-time token, good until {given['expires'][:19]} UTC:")
    print(f"  {given['token']}")
    if "redis" in given:
        _print_acl(given["redis"], "First make its Redis user")
    print("On the worker's machine, with the hub's certificate authority:")
    print(
        f"  rapd3 worker start {args.name} --hub https://HUB:PORT --ca CA.pem "
        f"--join {given['token']}"
    )
    return 0


def _print_acl(redis: dict, what: str) -> None:
    """The commands an administrator runs on every Redis server, since users are not
    replicated (decision 39, amended)."""
    servers = redis.get("servers") or []
    on = f"each of {', '.join(servers)}" if len(servers) > 1 else "every server"
    print(f"{what} on {on} (the master and every replica), in redis-cli as an administrator:")
    for line in redis["commands"]:
        print(f"  {line}")
    if redis.get("servers_unknown"):
        print(f"  (the hub could not list the servers: {redis['servers_unknown']})")


def main_pool_remove(args: argparse.Namespace) -> int:
    place = Place(args.data)
    client = _client(args, place, "pool remove-worker")
    if client is None:
        return 2
    try:
        removed = client.remove_worker(args.name)
    except (HubError, httpx.HTTPError) as error:
        print(f"rapd3 pool remove-worker: {error}", file=sys.stderr)
        return 2
    print(f"worker {args.name} removed: its tokens no longer work")
    if "redis" in removed:
        _print_acl(removed["redis"], "Delete its Redis user")
    return 0


def storage_for(master: Path, workers: list[dict]) -> tuple[str, str]:
    """The storage and key a master file is recorded under: of the storages the pool's
    workers read, the one whose mount holds it most narrowly, the key its path below
    that mount; else `local`, the key its whole path. Paths are compared resolved, so a
    link on the way, as /data may be, still matches. A storage mounted at / holds
    anything, and keeps the whole path as its key."""
    master = master.expanduser().resolve()
    best: tuple[int, str, str] | None = None
    for worker in workers:
        for name, mount in ((worker.get("ready") or {}).get("storage") or {}).items():
            root = Path(mount).expanduser().resolve()
            if root == Path(root.anchor) or not master.is_relative_to(root):
                continue
            if best is None or len(root.parts) > best[0]:
                best = (len(root.parts), name, master.relative_to(root).as_posix())
    return (best[1], best[2]) if best else ("local", str(master))


def main_process(args: argparse.Namespace) -> int:
    place = Place(args.data)
    master = args.master.expanduser().resolve()
    if not master.is_file():
        print(f"rapd3 process: no file {master}", file=sys.stderr)
        return 2
    client = _client(args, place, "process")
    if client is None:
        return 2
    if args.model and _keep(client, place.project_id(), args, "process") is None:
        return 2
    try:
        settings = dict(_setting(t) for t in args.set)
        storage, key = storage_for(master, client.workers())
        dataset = client.add_dataset(storage=storage, key=key, first=args.first, last=args.last)
        job = client.queue_job(
            pipeline=args.pipeline,
            dataset_id=dataset["dataset_id"],
            settings=settings,
            priority=args.priority,
            standard=True,
            requester={"kind": "person", "id": os.environ.get("USER", "cli")},
        )
        after = client.jobs(waits_for=job["job_id"])
    except (HubError, httpx.HTTPError, ValueError) as error:
        print(f"rapd3 process: {error}", file=sys.stderr)
        return 2
    print(
        f"job {job['job_id']} queued: {args.pipeline} on {master.name} "
        f"(dataset {dataset['dataset_id']})",
        flush=True,
    )
    for then in reversed(after):  # oldest first
        names = [i["name"] for i in then.get("inputs") or [] if i["kind"] == "project_file"]
        print(
            f"job {then['job_id']} queued by {then['requester']['id']}: {then['pipeline']}"
            f"{' with ' + ' and '.join(names) if names else ''}, once it succeeds",
            flush=True,
        )
    jobs = [job["job_id"], *(t["job_id"] for t in reversed(after))]
    if args.no_follow:
        return 0
    codes = []
    for j in jobs:
        if len(jobs) > 1:
            print(f"-- job {j}", flush=True)
        codes.append(follow(client, j))
    return max(codes)


def _keep(client: HubClient, project: str, args, name: str) -> tuple[str, str | None] | None:
    """Keep the model, and its free set if given, in the project: their names, or None."""
    model = args.model.expanduser().resolve()
    free = args.free_set.expanduser().resolve() if args.free_set else None
    for path in (model, free):
        if path and not path.is_file():
            print(f"rapd3 {name}: no file {path}", file=sys.stderr)
            return None
    try:
        kept = client.add_project_file(project, model, kind="model")
        if free:
            client.add_project_file(project, free, kind="free_set", goes_with=model.name)
    except (HubError, httpx.HTTPError) as error:
        print(f"rapd3 {name}: {error}", file=sys.stderr)
        return None
    what = model.name + (f" with the free set of {free.name}" if free else "")
    print(f"{what}: {'kept' if kept['new'] else 'already kept'} in project {project}", flush=True)
    return model.name, free.name if free else None


def _queue_refine(client: HubClient, place: Place, args, job_id: str, name: str) -> str | None:
    """Keep the model as a project file and queue dimple-refine on the job's merged data."""
    project = args.project or place.project_id()
    names = _keep(client, project, args, name)
    if names is None:
        return None
    model, free = names
    inputs = [
        {"as": "merged", "kind": "result", "job_id": job_id, "role": "merged"},
        {"as": "model", "kind": "project_file", "project_id": project, "name": model},
    ]
    if free:
        inputs.append(
            {"as": "free_set", "kind": "project_file", "project_id": project, "name": free}
        )
    try:
        fit = client.queue_job(
            pipeline="dimple-refine",
            settings=dict(_setting(t) for t in args.set_dimple),
            priority=args.priority,
            requester={"kind": "person", "id": os.environ.get("USER", "cli")},
            inputs=inputs,
        )
    except (HubError, httpx.HTTPError, ValueError) as error:
        print(f"rapd3 {name}: {error}", file=sys.stderr)
        return None
    print(f"job {fit['job_id']} queued: dimple-refine", flush=True)
    return fit["job_id"]


def main_project_add(args: argparse.Namespace) -> int:
    place = Place(args.data)
    client = _client(args, place, "project add")
    if client is None:
        return 2
    path = args.file.expanduser().resolve()
    if not path.is_file():
        print(f"rapd3 project add: no file {path}", file=sys.stderr)
        return 2
    project = args.project or place.project_id()
    try:
        kept = client.add_project_file(project, path, kind=args.kind, goes_with=args.goes_with)
    except (HubError, httpx.HTTPError) as error:
        print(f"rapd3 project add: {error}", file=sys.stderr)
        return 2
    print(f"{path.name}: {'kept' if kept['new'] else 'already kept'} in project {project}")
    return 0


def main_project_files(args: argparse.Namespace) -> int:
    place = Place(args.data)
    client = _client(args, place, "project files")
    if client is None:
        return 2
    project = args.project or place.project_id()
    try:
        files = client.project_files(project)
    except (HubError, httpx.HTTPError) as error:
        print(f"rapd3 project files: {error}", file=sys.stderr)
        return 2
    print(f"project {project}")
    for f in sorted(files, key=lambda f: f["added"]):
        extra = f"  for {f['goes_with']}" if f.get("goes_with") else ""
        print(f"  {f['added'][:19]}  {f['kind']:<9} {f['name']}  {f['size']:,} bytes{extra}")
    return 0


def main_refine(args: argparse.Namespace) -> int:
    place = Place(args.data)
    client = _client(args, place, "refine")
    if client is None:
        return 2
    job_id = args.job
    try:
        client.job(job_id)
    except HubError:
        try:  # a result id names its job
            job_id = client.result(args.job)["job_id"]
        except (HubError, httpx.HTTPError) as error:
            print(f"rapd3 refine: no job or result {args.job}: {error}", file=sys.stderr)
            return 2
    fit = _queue_refine(client, place, args, job_id, "refine")
    if fit is None:
        return 2
    return 0 if args.no_follow else follow(client, fit)


def follow(client: HubClient, job_id: str, *, out=sys.stdout) -> int:
    """Print the job's events as the hub records them, until it ends."""
    for event in client.events(job_id=job_id):
        print(describe_event(event), file=out, flush=True)
        if event["kind"] == "job.finished" or (
            event["kind"] == "job.lost" and not event["requeued"]
        ):
            break
    state = client.job(job_id)["state"]
    return 0 if state in ("succeeded", "negative") else 1


def describe_event(event: dict) -> str:
    at = datetime.fromisoformat(event["at"]).astimezone().strftime("%H:%M:%S")
    match event["kind"]:
        case "job.queued":
            return f"{at}  queued"
        case "job.started":
            return f"{at}  started on {event['worker']} (attempt {event['attempt']})"
        case "job.step":
            figures = _figures(event.get("summary_partial") or {}, event.get("step"))
            return f"{at}  {event['step']} done" + (f": {figures}" if figures else "")
        case "job.waiting":
            reasons = "; ".join(f"{w}: {r}" for w, r in event.get("workers", {}).items())
            return f"{at}  waiting: {event['message']}" + (f" ({reasons})" if reasons else "")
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


def _figures(summary: dict, step: str | None = None) -> str:
    """The few figures a person looks at first, from a reduce summary so far.

    For a step before scaling, what that step found: spots and the fraction
    indexed after indexing, the mosaicity after integration.
    A `fit-ligand` summary gives R and R-free after refinement and the largest blob.
    A `characterise` summary gives the lattice, its cell and the fraction indexed.
    """
    if lattice := summary.get("lattice"):
        c = lattice["cell"]
        parts = [
            lattice["lattice"]["lattice"],
            " ".join(f"{c[k]['value']:.1f}" for k in ("a", "b", "c")),
            f"{lattice['indexed_fraction']:.0%} indexed",
        ]
        if estimate := summary.get("resolution_estimate"):
            parts.append(f"spots to {estimate['d']:.1f} Å")
        return ", ".join(parts)
    if (ref := summary.get("refinement")) and (ref.get("r_free") or {}).get("after") is not None:
        parts = [f"R {ref['r_work']['after']:.3f}, R-free {ref['r_free']['after']:.3f}"]
        if ref.get("d_high"):
            parts.append(f"{ref['d_high']:.2f} Å")
        placed = (summary.get("model") or {}).get("placement")
        if placed:
            parts.append(placed.replace("_", " "))
        if (summary.get("free_set") or {}).get("kind") == "reference":
            parts.append("reference free set")
        blobs = summary.get("blobs") or []
        if blobs:
            top = blobs[0]
            parts.append(
                f"{len(blobs)} blob{'s' if len(blobs) > 1 else ''}, largest "
                f"{top['peak_sigma']:.1f}σ {top['volume']:.0f} Å³"
            )
        elif "blobs" in summary:
            parts.append("no blobs")
        return ", ".join(parts)
    if step == "free set" and (free := summary.get("free_set")):
        copied, extended = free.get("copied") or 0, free.get("extended") or 0
        if copied + extended:
            text = (
                f"{free.get('file_name')}: flags copied for {copied:,} reflections, "
                f"extended to {extended:,}"
            )
            if free.get("indexing") == "reindexed":
                text += f", reindexed {free['reindexed']}"
            elif free.get("indexing") == "unchecked":
                text += ", indexing not checked"
            return text
    processing = summary.get("processing") or {}
    if step == "index":
        spots = (summary.get("extras") or {}).get("mxi.spots")
        found = [f"{spots:,} spots"] if spots is not None else []
        if processing.get("fraction_indexed") is not None:
            found.append(f"{processing['fraction_indexed']:.0%} indexed")
        return ", ".join(found)
    if step == "integrate" and (processing.get("mosaicity") or {}).get("value") is not None:
        return f"mosaicity {processing['mosaicity']['value']:.3f}°"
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
    if not parts and processing.get("fraction_indexed") is not None:
        parts.append(f"{processing['fraction_indexed']:.0%} indexed")
    return ", ".join(parts)
