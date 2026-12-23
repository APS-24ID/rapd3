"""rapd3's website twice, side by side: as staff see it, and as a group's member does.

    uv run python scripts/two_views.py

For development, before sign-in. Both addresses show one hub of made-up people,
samples and datasets, with a new dataset every so often; they answer this machine only,
unless told otherwise. It runs its own MongoDB in a folder deleted at the end, so it
never touches a rapd3 that is in use, and whatever is changed in it is gone when it
stops (Ctrl-C).

The people and samples live in another system, as they may at a site: a folder of files,
with the example connector (`packages/rapd3/examples/folder_connector.py`) beside it.
Changes are asked of it, and it answers in a second or so. `--slow 30` has it take that
many seconds, to see what waits; `--no-home` keeps the records in rapd3 alone.

To look from other computers, give this machine's address and the network to answer:
`--listen ADDRESS --allow NETWORK/24`. There is no sign-in: whoever is on that network
can see and change the made-up records, as staff too. Anyone else is refused.

The website must be built first: `npm ci && npm run build` in `web/`.
"""

import argparse
import importlib.util
import ipaddress
import itertools
import signal
import socket
import sys
import tempfile
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BY = {"kind": "person", "id": "two-views"}
RULE = {"kind": "rule", "id": "standard-reduce@1.0.0"}
WORKER = "example-worker"
EXAMPLE = ROOT / "packages/rapd3/examples/folder_connector.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def only_from(app, network):
    """The app, for this machine and callers whose own address is in `network`."""

    async def limited(scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            caller = ipaddress.ip_address((scope.get("client") or ("0.0.0.0", 0))[0])
            if not (caller.is_loopback or (network and caller in network)):
                if scope["type"] == "http":
                    await send({"type": "http.response.start", "status": 403, "headers": []})
                    await send({"type": "http.response.body", "body": b"not from this network"})
                return
        await app(scope, receive, send)

    return limited


def bound(address: str, port: int) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((address, port))
    return s


class World:
    """Three groups: one whose members Ada looks after, with beamtime now; one she is a
    plain member of; and one she is not in. `home`: the example system they live in."""

    def __init__(self, hub, folder: Path, home=None):
        self.hub, self.folder, self.home = hub, folder, home
        self.made = _load("contract_data", ROOT / "packages/rapd3/tests/contract_data.py")
        self.count = itertools.count(1)
        self.offset = timedelta()
        hub.clock = lambda: self.at().isoformat(timespec="milliseconds")

    def at(self, **ago) -> datetime:
        return datetime.now(UTC) - self.offset - timedelta(**ago)

    def make(self, kind: str, **values) -> str:
        if self.home is not None:
            from rapd3.ids import new_id

            made = new_id()
            if kind == "membership":  # as that system knows them
                made = f"{values['group_id']}:{values['user_id']}"
            self.home.write(kind, made, values)
            return made
        return self.hub.records.create(kind, values, by=BY).id

    def fill_records(self) -> None:
        make = self.make
        people = {
            name: make(
                "user", user_name=f"{name} Example", email=f"{name.lower()}@example.org", **more
            )
            for name, more in {
                "Stan": {"staff": True},
                "Ada": {},
                "Bob": {},
                "Cleo": {"status": "PROBATION"},
                "Dev": {},
                "Eve": {},
                "Finn": {},
            }.items()
        }
        self.staff, self.member = people["Stan"], people["Ada"]
        groups = {}
        for name, members in {
            "Example group": {"Bob": ["pi"], "Ada": ["admin", "contact"], "Cleo": []},
            "Second example group": {"Dev": ["pi", "admin"], "Ada": []},
            "Other group": {"Eve": ["pi", "admin"], "Finn": []},
        }.items():
            groups[name] = make("group", group_name=name, institution="Example University")
            for person, roles in members.items():
                make(
                    "membership",
                    user_id=people[person],
                    group_id=groups[name],
                    roles=["member", *roles],
                )
        hours = lambda n: self.at(hours=-n).isoformat()  # noqa: E731
        plan = (  # group, its projects with their samples, beamline, sessions as hours from now
            ("Example group", {"lysozyme": 5, "thaumatin": 3}, "X", ((-600, -576), (-5, 19))),
            ("Second example group", {"insulin": 4}, "Y", ((-200, -176), (400, 424))),
            ("Other group", {"kinase": 6, "protease": 4}, "Y", ((-300, -276), (-3, 21))),
        )
        self.running, self.past = [], []
        numbers = itertools.count(41)
        for g, (name, projects, beamline, times) in enumerate(plan, 1):
            sessions = [
                make(
                    "session",
                    group_id=groups[name],
                    session_number=next(numbers),
                    beamline=beamline,
                    start_time=hours(start),
                    end_time=hours(end),
                )
                for start, end in times
            ]
            samples = []
            for project, how_many in projects.items():
                project_id = make(
                    "project",
                    group_id=groups[name],
                    project_name=project,
                    spacegroup="P212121",
                    collection_type="NATIVE",
                )
                for _ in range(how_many):
                    n = len(samples) + 1
                    samples.append(
                        make(
                            "sample",
                            group_id=groups[name],
                            project_id=project_id,
                            sample_name=f"{project[:4]}_{n}",
                            puck_name=f"EX_{g}",
                            puck_pos=str(n),
                            experiment_mode="auto",
                            session_ids=[sessions[-1] if times[-1][0] < 0 else sessions[0]],
                        )
                    )
            self.past.append((times[0][0], sessions[0], beamline, itertools.cycle(samples)))
            if times[-1][0] < 0:
                self.running.append((sessions[-1], beamline, itertools.cycle(samples)))

    def fill_datasets(self) -> None:
        hub = self.hub
        hub.add_worker(WORKER)
        for began, *past in self.past:
            for n in range(4):
                self.offset = timedelta(hours=-began - 2 - n)
                self.finish(self.start(self.collect(*past)))
        for now in self.running:
            for minutes in (90, 60, 30):
                self.offset = timedelta(minutes=minutes)
                self.finish(self.start(self.collect(*now)))
            self.offset = timedelta(minutes=12)
            job = self.start(self.collect(*now))
            hub.finish_job(job.id, 1, WORKER, "failed", step="index", reason="no lattice found")
            self.offset = timedelta()
        self.offset = timedelta(minutes=20)
        hub.add_dataset(
            storage="beamline-data", key="tests/by_hand_master.h5", first=1, last=100
        )  # of no session: the staff's alone
        self.offset = timedelta()

    def collect(self, session_id: str, beamline: str, samples) -> str:
        n = next(self.count)
        dataset, _ = self.hub.add_dataset(
            storage="beamline-data",
            key=f"run_{n}/example_{n}_master.h5",
            first=1,
            last=1800,
            meta={
                "beamline": beamline,
                "session_id": session_id,
                "sample_id": next(samples),
                "run_number": n,
            },
        )
        return dataset.id

    def start(self, dataset_id: str):
        job = self.hub.queue_job(
            pipeline="mxi-reduce", dataset_id=dataset_id, requester=RULE, standard=True
        )
        return self.hub.start_job(job.id, WORKER)

    def finish(self, job) -> None:
        from rapd3.contract.result import seal
        from rapd3.ids import new_id

        place = self.folder / "results" / job.id
        document, files = self.made.make_reduce(place, self.folder / "data" / job.id)
        document |= {"result_id": new_id(), "job_id": job.id}
        document["provenance"]["execution"]["worker"] = {"id": WORKER, "host": "example"}
        for f in document["files"]:
            f["where"]["path"] = f"{job.id}/{f['where']['path']}"
        done = self.hub.finish_job(
            job.id, 1, WORKER, "succeeded", document=seal(document), files=files
        )
        if done.state != "succeeded":
            raise RuntimeError(f"the made-up result was refused: {done.reason}")

    def go_on(self, stop: threading.Event, every_s: float) -> None:
        """A dataset at a time, each group with beamtime in turn."""
        for now in itertools.islice(itertools.cycle(self.running), 200):
            if stop.wait(every_s / 2):
                return
            job = self.start(self.collect(*now))
            for step in ("find", "index", "integrate", "scale"):
                self.hub.record_step(job.id, 1, WORKER, step, "started")
                if stop.wait(every_s / 8):
                    return
            self.finish(job)


def main() -> int:
    import uvicorn

    from rapd3.hub.api import SITE, make_app
    from rapd3.hub.hub import Hub
    from rapd3.hub.store import open_store

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--staff-port", type=int, default=8751)
    parser.add_argument("--user-port", type=int, default=8752)
    parser.add_argument("--every", type=float, default=60, help="seconds between new datasets")
    parser.add_argument("--no-home", action="store_true", help="keep the records in rapd3 alone")
    parser.add_argument(
        "--slow", type=float, default=0, metavar="SECONDS", help="how long their system takes"
    )
    parser.add_argument("--listen", metavar="ADDRESS", help="also answer on this address")
    parser.add_argument(
        "--allow",
        type=ipaddress.ip_network,
        metavar="NETWORK",
        help="with --listen: the only network answered there, such as 192.0.2.0/24",
    )
    args = parser.parse_args()
    if bool(args.listen) != bool(args.allow):
        parser.error("--listen and --allow go together")
    if args.listen and ipaddress.ip_address(args.listen).is_unspecified:
        parser.error("--listen takes one address of this machine, not all of them")
    addresses = ["127.0.0.1", *([args.listen] if args.listen else [])]
    if not (SITE / "index.html").is_file():
        print("build the website first: npm ci && npm run build, in web/", file=sys.stderr)
        return 2
    stop = threading.Event()
    for one in (signal.SIGINT, signal.SIGTERM):
        signal.signal(one, lambda *_: stop.set())
    with tempfile.TemporaryDirectory(prefix="rapd3-two-views-") as name:
        folder = Path(name)
        (folder / "mongo").mkdir()
        mongo = _load("workspace_conftest", ROOT / "conftest.py").MongoServer(folder / "mongo")
        try:
            hub = Hub(open_store(mongo.url, "rapd3_two_views"))
            example = _load("folder_connector", EXAMPLE)
            home = None if args.no_home else example.Home(folder / "home")
            world = World(hub, folder, home)
            world.fill_records()
            storages = {"results": folder / "results", "projects": folder / "projects"}
            servers, where = [], []
            for user, port, whose in (
                (world.staff, args.staff_port, "staff"),
                (world.member, args.user_port, "a user"),
            ):
                app = make_app(hub, storages=storages, view_as=user)
                config = uvicorn.Config(
                    only_from(app, args.allow),
                    proxy_headers=False,  # the caller's address is the connection's own
                    log_level="warning",
                    timeout_graceful_shutdown=1,
                )
                server = uvicorn.Server(config)
                sockets = [bound(address, port) for address in addresses]
                thread = threading.Thread(
                    target=server.run, kwargs={"sockets": sockets}, daemon=True
                )
                thread.start()
                servers.append((server, thread))
                where += [f"as {whose}: http://{address}:{port}" for address in addresses]
            if home is not None:
                carried = home.carry_out
                home.carry_out = lambda change: (stop.wait(args.slow), carried(change))[1]
                reached = example.Hub(
                    f"http://127.0.0.1:{args.staff_port}", hub.connectors.add("example-home")
                )
                connector = example.FolderConnector(home, reached)
                while not servers[0][0].started and servers[0][1].is_alive():
                    stop.wait(0.1)
                connector.start()
                threading.Thread(
                    target=connector.run, args=(stop.is_set,), kwargs={"wait": 1}, daemon=True
                ).start()
            world.fill_datasets()
            print("\n".join(where), flush=True)
            work = threading.Thread(target=world.go_on, args=(stop, args.every), daemon=True)
            work.start()
            while not stop.wait(1):
                if not all(thread.is_alive() for _, thread in servers):
                    print("an address could not be served: is its port in use?", file=sys.stderr)
                    stop.set()
            for server, thread in servers:
                server.should_exit = True
                thread.join(5)
            work.join(5)
            hub.store.close()
        finally:
            mongo.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
