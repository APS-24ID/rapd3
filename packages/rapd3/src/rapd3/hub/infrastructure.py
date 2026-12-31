"""What of rapd3 runs where, for `GET /api/v1/infrastructure` and the website's page.

The hub reports itself, its database and its message layer, and its workers as they
report themselves. The services beside it, a beamline's sender and the outlet, each
set a heartbeat in the hub's message layer, saying where they run and what they do
(`service_beat`). The hub knows no more of them: one that sets none is shown as not
heard from, which is not the same as stopped.

Addresses are given without users, and nothing here is a password.
"""

import ipaddress
import json
import os
import shutil
import socket
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from rapd3 import __version__
from rapd3.machine import first_host, here
from rapd3.runner.pipeline import NOT_NAMED

SENDER_BEAT = "sender:hb"
OUTLET_BEAT = "outlet:hb"
BEAT_S = 10.0  # how often a service sets its heartbeat
SILENT_S = 60.0  # no heartbeat for this long: the service has stopped
BEHIND_S = 300.0  # an outlet further behind rapd3's newest change than this: warn
RECENT = timedelta(hours=24)

STARTED = datetime.now(UTC).isoformat(timespec="seconds")  # this process, near enough


def process(toward: str | None = None) -> dict[str, Any]:
    """Where the calling process runs, and since when. `toward`: a server it uses, to
    know which of the machine's addresses to give."""
    return here(toward) | {
        "pid": os.getpid(),
        "started": STARTED,
        "version": __version__,
    }


def service_beat(details: dict[str, str], **more: Any) -> dict[str, Any]:
    """A service's heartbeat: where it runs, and what it does, in a few words each."""
    at = datetime.now(UTC).isoformat(timespec="milliseconds")
    toward = next((host for used in more.get("uses") or [] for host in used["hosts"]), None)
    return {"at": at} | process(toward) | {"details": details} | more


def plainly(address) -> str:
    """A message layer's address (`rapd3.bus.address`) in words, without its user."""
    hosts = ", ".join(f"{host}:{port}" for host, port in address.hosts)
    return f"{address.master}, through Sentinel at {hosts}" if address.sentinel else hosts


def redis_in_use(hosts) -> dict[str, Any]:
    """The Redis servers a service relies on, for its heartbeat's `uses`."""
    return {"part": "Redis", "hosts": sorted({host for host, _ in hosts})}


def _age(at: str | None, now: datetime) -> float | None:
    try:
        return round((now - datetime.fromisoformat(at)).total_seconds(), 1)
    except (TypeError, ValueError):
        return None


def service(name: str, raw: str | None, now: datetime) -> dict[str, Any]:
    """One service as its heartbeat says: `state` is up, warning, silent or unknown."""
    out: dict[str, Any] = {
        "name": name,
        "state": "unknown",
        "message": "not heard from by this hub",
        "host": None,
        "address": None,
        "system": None,
        "pid": None,
        "started": None,
        "version": None,
        "age_s": None,
        "details": {},
        "uses": [],
    }
    if raw is None:
        return out
    try:
        beat = json.loads(raw)
        age = _age(beat["at"], now)
    except (ValueError, KeyError, TypeError):
        return out | {"state": "warning", "message": "its heartbeat cannot be read"}
    out |= {k: beat.get(k) for k in ("host", "address", "system", "pid", "started", "version")}
    out |= {
        "age_s": age,
        "details": beat.get("details") or {},
        "uses": beat.get("uses") or [],
        "state": "up",
        "message": None,
    }
    behind = beat.get("behind_s") or 0
    if age is None or age > SILENT_S:
        out |= {"state": "silent", "message": "its heartbeat has stopped"}
    elif beat.get("problem"):
        out |= {"state": "warning", "message": str(beat["problem"])}
    elif behind > BEHIND_S:
        out |= {"state": "warning", "message": f"{behind:.0f} s behind rapd3"}
    return out


class Asked:
    """Answers that may be slow to come, as a name server's: each is asked for apart, waited
    for a moment the first time, and asked again once it is old."""

    def __init__(self, ask, *, wait_s: float = 1.0, keep_s: float = 600.0):
        self.ask, self.wait_s, self.keep_s = ask, wait_s, keep_s
        self.found: dict[Any, tuple[float, Any]] = {}
        self.asking: set = set()

    def get(self, key=None):
        at, answer = self.found.get(key, (None, None))
        if (at is None or time.monotonic() - at > self.keep_s) and key not in self.asking:
            self.asking.add(key)
            thread = threading.Thread(target=self._ask, args=(key,), daemon=True)
            thread.start()
            if at is None:
                thread.join(self.wait_s)
                answer = self.found.get(key, (None, None))[1]
        return answer

    def _ask(self, key) -> None:
        try:
            answer = self.ask(key)
        except Exception:
            answer = None
        self.found[key] = (time.monotonic(), answer)
        self.asking.discard(key)


def _is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text.strip("[]"))
    except ValueError:
        return False
    return True


def _name_of(address: str) -> str:
    return socket.gethostbyaddr(address)[0].split(".")[0]


def _of_this_machine(text: str) -> bool:
    if text == "localhost":
        return True
    return _is_address(text) and ipaddress.ip_address(text.strip("[]")).is_loopback


class Infrastructure:
    """Reads what runs where. `bus`: the hub's message layer; `folder`: the hub's data
    folder; `rules`: the planner's rules; `workers_at`: the address for workers on
    other machines, if the hub listens for them."""

    def __init__(
        self,
        hub,
        bus=None,
        *,
        site: str = "local",
        folder: Path | None = None,
        rules: list[str] | None = None,
        workers_at: str | None = None,
    ):
        self.hub, self.bus, self.site = hub, bus, site
        self.folder, self.rules, self.workers_at = folder, rules or [], workers_at
        self.names, self.addresses = Asked(_name_of), Asked(socket.gethostbyname)
        self.systems = Asked(lambda _: self.bus.systems())

    def read(self) -> dict[str, Any]:
        now = datetime.now(UTC)
        out = {
            "at": now.isoformat(timespec="milliseconds"),
            "hub": self._hub(),
            "database": self._database(),
            "messages": self._messages(),
            "services": self._services(now),
            "workers": self._workers(),
            "queue": self._queue(now),
        }
        return out | {"machines": self._machines(out)}

    def _machines(self, out: dict[str, Any]) -> list[dict[str, Any]]:
        """Every machine named in the rest, once each, the hub's own first. A program of
        rapd3's says where it runs; of a server there is only the address it is reached
        at, whose name the name server may know, and its system Redis."""
        machines: list[dict[str, Any]] = []

        def find(name: str | None, address: str | None) -> dict[str, Any] | None:
            by_address = (m for m in machines if address and m["address"] == address)
            by_name = (m for m in machines if name and m["name"] == name)
            return next(by_address, None) or next(by_name, None)

        for said in (out["hub"], *out["services"], *out["workers"]):
            if not said["host"]:
                continue
            address = said["address"] or self.addresses.get(said["host"])
            known = find(said["host"], address)
            if known is None:
                known = {"name": said["host"], "address": None, "system": None, "known_as": []}
                machines.append(known)
            known["address"] = known["address"] or address
            known["system"] = known["system"] or said["system"]
            if said["host"] not in known["known_as"]:
                known["known_as"].append(said["host"])
        servers = [m["address"].rpartition(":")[0] for m in out["database"]["members"]]
        servers += out["messages"]["hosts"]
        servers += [host for s in out["services"] for u in s["uses"] for host in u["hosts"]]
        ask_redis = getattr(self.bus, "systems", None) is not None
        for server in dict.fromkeys(servers):
            if _of_this_machine(server):
                known = machines[0]
            else:
                numbered = _is_address(server)
                address = server if numbered else self.addresses.get(server)
                known = find(None if numbered else server.split(".")[0], address)
                if known is None:
                    name = self.names.get(server) if numbered else server.split(".")[0]
                    system = (self.systems.get() or {}).get(server) if ask_redis else None
                    known = {"name": name, "address": address, "known_as": []}
                    known["system"] = _shorter(system)
                    machines.append(known)
            if server not in known["known_as"]:
                known["known_as"].append(server)
        return machines

    def _hub(self) -> dict[str, Any]:
        disk = None
        if self.folder is not None:
            try:
                usage = shutil.disk_usage(self.folder)
                disk = {"free": usage.free, "total": usage.total}
            except OSError:
                pass
        return process(first_host(self.bus)) | {
            "site": self.site,
            "folder": str(self.folder) if self.folder else None,
            "disk": disk,
            "rules": self.rules,
            "workers_at": self.workers_at,
        }

    def _database(self) -> dict[str, Any]:
        store = self.hub.store
        out: dict[str, Any] = {
            "name": store.name,
            "state": "up",
            "message": None,
            "set": None,
            "version": None,
            "size": None,
            "members": [],
        }
        try:
            stats = store.db.command("dbStats")
            out["size"] = int(stats.get("dataSize") or 0)
            out["version"] = store.client.server_info()["version"]
        except Exception as error:
            out |= {"state": "down", "message": _short(error)}
        topology = store.client.topology_description
        out["set"] = topology.replica_set_name
        for address, member in sorted(topology.server_descriptions().items()):
            kind = {"RSPrimary": "primary", "RSSecondary": "secondary"}.get(
                member.server_type_name, "not reached"
            )
            out["members"].append({"address": f"{address[0]}:{address[1]}", "role": kind})
        if out["state"] == "up" and any(m["role"] == "not reached" for m in out["members"]):
            out |= {"state": "warning", "message": "not every member can be reached"}
        return out

    def _messages(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kind": "local file",
            "state": "up",
            "message": None,
            "address": None,
            "hosts": [],
            "version": None,
        }
        address = getattr(self.bus, "address", None)
        if address is None:
            return out
        out["kind"] = "Redis through Sentinel" if address.sentinel else "Redis"
        out["address"], out["hosts"] = plainly(address), [host for host, _ in address.hosts]
        try:
            out["version"] = self.bus.version()
        except Exception as error:
            out |= {"state": "down", "message": _short(error)}
        return out

    def _services(self, now: datetime) -> list[dict[str, Any]]:
        found = []
        for name, key in (("sender", SENDER_BEAT), ("outlet", OUTLET_BEAT)):
            try:
                raw = self.bus.get_key(key) if self.bus is not None else None
            except Exception as error:
                found.append(service(name, None, now) | {"message": _short(error)})
                continue
            found.append(service(name, raw, now))
        return found

    def _workers(self) -> list[dict[str, Any]]:
        found = []
        for w in self.hub.workers():
            ready = w.ready or {}
            has = ready.get("has") or {}
            programs = has.get("programs") or {}
            found.append(
                {
                    "name": w.name,
                    "state": w.state,
                    "host": ready.get("host"),
                    "address": ready.get("address"),
                    "system": ready.get("system"),
                    "ready_at": w.ready_at,
                    "idle_since": w.idle_since,
                    "job": self._job(w.job_id),
                    "takes": ready.get("takes") or [],
                    "cannot": {
                        p: why for p, why in (ready.get("cannot") or {}).items() if why != NOT_NAMED
                    },
                    "rank": ready.get("rank"),
                    "cores": has.get("cores"),
                    "gpu": bool(has.get("gpu")),
                    "programs": {n: p.get("version") for n, p in sorted(programs.items())},
                    "storage": ready.get("storage") or {},
                }
            )
        return found

    def _job(self, job_id: str | None) -> dict[str, Any] | None:
        if job_id is None:
            return None
        try:
            job = self.hub.job(job_id)
        except LookupError:
            return None
        return {
            "job_id": job.id,
            "pipeline": job.pipeline,
            "dataset_id": job.dataset_id,
            "step": job.step,
            "started_at": job.started_at,
        }

    def _queue(self, now: datetime) -> dict[str, int]:
        since = (now - RECENT).isoformat(timespec="milliseconds")
        counts: Counter = Counter()
        try:
            jobs = self.hub.store.db.jobs
            for state in ("queued", "running"):
                counts[state] = jobs.count_documents({"state": state})
            for group in jobs.aggregate(
                [
                    {"$match": {"ended_at": {"$gte": since}}},
                    {"$group": {"_id": "$state", "n": {"$sum": 1}}},
                ]
            ):
                counts[group["_id"]] = group["n"]
        except Exception:  # the database, which says so for itself
            pass
        names = ("queued", "running", "succeeded", "negative", "failed", "lost", "cancelled")
        return {name: counts[name] for name in names}


def _shorter(system: str | None) -> str | None:
    """Redis's "Linux 5.14.0-1.el9.x86_64 x86_64", with the processor's kind said once."""
    if not system:
        return None
    name, _, kind = system.rpartition(" ")
    return f"{name.removesuffix(f'.{kind}')}, {kind}" if name else system


def _short(error: Exception) -> str:
    """What went wrong, in a line and without an address's user or password."""
    return type(error).__name__
