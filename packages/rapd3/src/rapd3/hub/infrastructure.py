"""What of rapd3 runs where, for `GET /api/v1/infrastructure` and the website's page.

The hub reports itself, its database and its message layer, and its workers as they
report themselves. The services beside it, a beamline's sender and the outlet, each
set a heartbeat in the hub's message layer, saying where they run and what they do
(`service_beat`). The hub knows no more of them: one that sets none is shown as not
heard from, which is not the same as stopped.

Addresses are given without users, and nothing here is a password.
"""

import json
import os
import platform
import shutil
import socket
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from rapd3 import __version__

SENDER_BEAT = "sender:hb"
OUTLET_BEAT = "outlet:hb"
BEAT_S = 10.0  # how often a service sets its heartbeat
SILENT_S = 60.0  # no heartbeat for this long: the service has stopped
BEHIND_S = 300.0  # an outlet further behind rapd3's newest change than this: warn
RECENT = timedelta(hours=24)

STARTED = datetime.now(UTC).isoformat(timespec="seconds")  # this process, near enough


def process() -> dict[str, Any]:
    """Where the calling process runs, and since when."""
    return {
        "host": socket.gethostname().split(".")[0],
        "pid": os.getpid(),
        "started": STARTED,
        "version": __version__,
    }


def service_beat(details: dict[str, str], **more: Any) -> dict[str, Any]:
    """A service's heartbeat: where it runs, and what it does, in a few words each."""
    at = datetime.now(UTC).isoformat(timespec="milliseconds")
    return {"at": at} | process() | {"details": details} | more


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
    out |= {k: beat.get(k) for k in ("host", "pid", "started", "version")}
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

    def read(self) -> dict[str, Any]:
        now = datetime.now(UTC)
        return {
            "at": now.isoformat(timespec="milliseconds"),
            "hub": self._hub(),
            "database": self._database(),
            "messages": self._messages(),
            "services": self._services(now),
            "workers": self._workers(),
            "queue": self._queue(now),
        }

    def _hub(self) -> dict[str, Any]:
        disk = None
        if self.folder is not None:
            try:
                usage = shutil.disk_usage(self.folder)
                disk = {"free": usage.free, "total": usage.total}
            except OSError:
                pass
        return process() | {
            "site": self.site,
            "system": f"{platform.system()} {platform.machine()}",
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
                    "ready_at": w.ready_at,
                    "idle_since": w.idle_since,
                    "job": self._job(w.job_id),
                    "takes": ready.get("takes") or [],
                    "cannot": ready.get("cannot") or {},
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


def _short(error: Exception) -> str:
    """What went wrong, in a line and without an address's user or password."""
    return type(error).__name__
