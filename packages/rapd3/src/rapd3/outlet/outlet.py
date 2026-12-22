"""The outlet: rapd3's record, followed by change stream, written for systems outside
rapd3 as records of their own, each announced by a notice (ADR 0016).

For each change to a dataset, job or result, one transaction reads rapd3's documents,
writes every outlet record the change touches whose content differs from what the
outlet holds, gives each a sequence number from a counter in the outlet's state
document, and saves the change stream's resume token there. Every such transaction
writes that one document, so sequence numbers rise in commit order. A record whose
content is unchanged is not written again and gets no notice, so seeing a change
twice does no harm.

After the commit, each record written gets a notice on the outlet's stream, and the
state's `sent` moves to the last one. After a restart, every record past `sent` is
announced again: notices are sent at least once, and a reader ignores a sequence it
has seen. A record updated in place keeps only its latest sequence, so a reader that
finds a gap reads the records past the last sequence it handled.

The outlet writes from when it was first started (`since` in its state), with no
backfill of what rapd3 did before.
"""

import json
import logging
import threading
import time
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING, MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from rapd3.outlet.records import KINDS, dataset_record, job_record, show, summary_record

log = logging.getLogger(__name__)

STREAM = "outlet"  # the notices, under the installation's prefix
BEAT = "outlet:hb"  # the heartbeat key, under the installation's prefix
NOTICE = "outlet.notice"
STATE = "outlet"  # the collection of the outlet's state document
STREAM_MAX = 100_000
BEAT_S = 10.0  # how often the heartbeat is set
WATCHED = ("datasets", "jobs", "results")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _iso(when: datetime | None) -> str | None:
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.isoformat(timespec="milliseconds")


def _plain(value: Any) -> Any:
    return str(value) if isinstance(value, ObjectId) else value


def notice(kind: str, record: dict) -> dict:
    """What a notice says of a record: enough to filter it, and to show where a job
    stands and its result's main figures, without reading it. A result summary's state
    is its outcome."""
    return {
        "seq": record["seq"],
        "kind": kind,
        "v": record["v"],
        "id": _plain(record["_id"]),
        "dataset_id": _plain(record["_id"] if kind == "dataset" else record.get("dataset_id")),
        "series_unique_id": record.get("series_unique_id"),
        "session_id": record.get("session_id"),
        "group": record.get("group"),
        "pipeline": record.get("pipeline"),
        "state": record["outcome"] if kind == "result_summary" else record["state"],
        "show": show(kind, record),
    }


def _content(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k not in ("seq", "written")}


class Outlet:
    """Follows rapd3's database `source` and writes the outlet's database `target`,
    both on the replica set `client` reaches; notices and the heartbeat go to `bus`."""

    def __init__(
        self,
        client: MongoClient,
        source: str,
        target: str,
        bus,
        *,
        stream_max: int = STREAM_MAX,
        beat_s: float = BEAT_S,
        clock=now,
    ):
        concerns = {
            "write_concern": WriteConcern("majority", j=True),
            "read_concern": ReadConcern("majority"),
        }
        self.client = client
        self.source = client.get_database(source, **concerns)
        self.target = client.get_database(target, **concerns)
        self.bus = bus
        self.stream_max = stream_max
        self.beat_s = beat_s
        self.clock = clock
        self.behind_s = 0.0
        self._beaten: float | None = None
        self._token_kept: Any = None

    # The outlet's state

    def state(self) -> dict | None:
        return self.target[STATE].find_one({"_id": "state"})

    def prepare(self) -> None:
        """Make the outlet's collections and indexes, as a reader queries them."""
        for info in KINDS.values():
            records = self.target[info["collection"]]
            records.create_index([("seq", ASCENDING)], unique=True)
            records.create_index([("series_unique_id", ASCENDING)])
            records.create_index([("session_id", ASCENDING), ("seq", ASCENDING)])
            records.create_index([("group", ASCENDING), ("seq", ASCENDING)])
            if info["collection"] != "datasets":
                records.create_index([("dataset_id", ASCENDING)])

    def _watch(self, token):
        match = {
            "ns.coll": {"$in": list(WATCHED)},
            "operationType": {"$in": ["insert", "update", "replace"]},
        }
        return self.source.watch([{"$match": match}], resume_after=token, max_await_time_ms=500)

    def open(self):
        """The change stream, from where the outlet left off; the first time, from now.
        Records past the last notice sent are announced first."""
        state = self.state()
        if state is None:
            stream = self._watch(None)
            first = {
                "_id": "state",
                "since": self.clock(),
                "resume_token": stream.resume_token,
                "seq": 0,
                "sent": 0,
            }
            try:
                self.target[STATE].insert_one(first)
                log.info("outlet: switched on, writing from %s", first["since"])
                self._token_kept = stream.resume_token
                return stream
            except DuplicateKeyError:  # another outlet started first
                stream.close()
                state = self.state()
        self.announce()
        self._token_kept = state["resume_token"]
        return self._watch(state["resume_token"])

    # Following

    def run(self, stop: threading.Event) -> None:
        """Follow rapd3's database until `stop` is set."""
        self.prepare()
        with self.open() as stream:
            self.beat(stream)
            while not stop.is_set():
                change = stream.try_next()
                if change is None:
                    self.behind_s = 0.0
                else:
                    wall = change.get("wallTime")
                    if wall is not None:
                        wall = wall if wall.tzinfo else wall.replace(tzinfo=UTC)
                        self.behind_s = max(0.0, (datetime.now(UTC) - wall).total_seconds())
                    self.handle(change)
                self.beat(stream, idle=change is None)

    def handle(self, change: dict) -> list[dict]:
        """One change: its records written in one transaction with the resume token,
        then announced. Returns the notices sent."""
        coll = change["ns"]["coll"]
        key = change["documentKey"]["_id"]
        at = _iso(change.get("wallTime")) or self.clock()
        token = change["_id"]
        with self.client.start_session() as session:
            notices = session.with_transaction(
                lambda s: self._apply(s, coll, key, at, token),
                read_concern=ReadConcern("snapshot"),
                write_concern=WriteConcern("majority", j=True),
            )
        self._token_kept = token
        self.send(notices)
        return notices

    def _apply(self, s, coll: str, key, at: str, token) -> list[dict]:
        src = self.source
        if coll == "datasets":
            touched = [("dataset", key)]
            jobs = src.jobs.find({"dataset_id": key}, {"_id": 1}, session=s)
            touched += [("job", j["_id"]) for j in jobs]
            touched += [
                ("result_summary", r["_id"])
                for r in src.results.find({"dataset_id": key}, {"_id": 1}, session=s)
            ]
        elif coll == "jobs":
            touched = [("job", key)]
        else:
            result = src.results.find_one({"_id": key}, {"job_id": 1}, session=s)
            touched = [("result_summary", key)]
            if result is not None:
                touched.append(("job", result["job_id"]))
        notices = []
        for kind, record_id in touched:
            record = self._record(s, kind, record_id, at)
            if record is not None:
                written = self._write(s, kind, record)
                if written is not None:
                    notices.append(written)
        self.target[STATE].update_one(
            {"_id": "state"}, {"$set": {"resume_token": token}}, session=s
        )
        return notices

    def _record(self, s, kind: str, record_id, at: str) -> dict | None:
        src = self.source

        def one(collection: str, value):
            return None if value is None else src[collection].find_one({"_id": value}, session=s)

        if kind == "dataset":
            dataset = one("datasets", record_id)
            return None if dataset is None else dataset_record(dataset)
        if kind == "job":
            job = one("jobs", record_id)
            if job is None:
                return None
            held = self.target.jobs.find_one({"_id": record_id}, session=s) or {}
            progress = held.get("progress") or {}
            changed = progress.get("changed") if progress.get("step") == job.get("step") else at
            return job_record(
                job,
                one("datasets", job.get("dataset_id")),
                one("results", job.get("result_id")),
                changed,
            )
        result = one("results", record_id)
        if result is None:
            return None
        job = one("jobs", result.get("job_id"))
        return summary_record(result, job, one("datasets", result.get("dataset_id")))

    def _write(self, s, kind: str, record: dict) -> dict | None:
        """Upsert the record on its id with the next sequence, unless the outlet already
        holds the same content; returns its notice, if written."""
        records = self.target[KINDS[kind]["collection"]]
        held = records.find_one({"_id": record["_id"]}, session=s)
        if held is not None and _content(held) == record:
            return None
        state = self.target[STATE].find_one_and_update(
            {"_id": "state"},
            {"$inc": {"seq": 1}},
            return_document=ReturnDocument.AFTER,
            session=s,
        )
        written = {"seq": state["seq"], "written": self.clock()}
        doc = {"_id": record["_id"], "v": record["v"], **written} | record
        records.replace_one({"_id": record["_id"]}, doc, upsert=True, session=s)
        return notice(kind, doc)

    # Notices

    def send(self, notices: list[dict]) -> None:
        for said in notices:
            self.bus.add(
                STREAM,
                NOTICE,
                said,
                sender="outlet",
                v=1,
                msg_id=f"outlet-{said['seq']}",
                maxlen=self.stream_max,
            )
        if notices:
            self.target[STATE].update_one({"_id": "state"}, {"$max": {"sent": notices[-1]["seq"]}})

    def announce(self) -> list[dict]:
        """Every record past the last notice sent, announced in sequence."""
        state = self.state()
        if state is None:
            return []
        found = [
            notice(kind, doc)
            for kind, info in KINDS.items()
            for doc in self.target[info["collection"]].find({"seq": {"$gt": state["sent"]}})
        ]
        found.sort(key=lambda n: n["seq"])
        if found:
            log.info("outlet: announcing %d records past %d", len(found), state["sent"])
        self.send(found)
        return found

    # The heartbeat

    def beat(self, stream=None, *, idle: bool = False, force: bool = False) -> dict | None:
        """Set the heartbeat, at most every `beat_s`. While idle, also keep the change
        stream's latest resume token, so a quiet rapd3 never leaves the outlet resuming
        from a point its oplog has dropped."""
        t = time.monotonic()
        if not force and self._beaten is not None and t - self._beaten < self.beat_s:
            return None
        self._beaten = t
        if idle and stream is not None and stream.resume_token is not None:
            token = stream.resume_token
            if token != self._token_kept:
                self.target[STATE].update_one({"_id": "state"}, {"$set": {"resume_token": token}})
                self._token_kept = token
        state = self.state() or {}
        beat = {
            "at": self.clock(),
            "behind_s": round(self.behind_s, 3),
            "seq": state.get("seq", 0),
            "sent": state.get("sent", 0),
            "since": state.get("since"),
        }
        self.bus.set_key(BEAT, json.dumps(beat))
        return beat
