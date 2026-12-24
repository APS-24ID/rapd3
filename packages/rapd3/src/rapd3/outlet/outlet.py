"""The outlet: rapd3's record, followed by change stream, written for systems outside
rapd3 as records of their own (ADR 0016). One kind, the summary, is a line on each
dataset ready to show, and is sent on a Redis stream whenever it changes (ADR 0019).

For each change to a dataset, job or result, one transaction reads rapd3's documents,
writes every outlet record the change touches whose content differs from what the
outlet holds, gives each a sequence number from a counter in the outlet's state
document, and saves the change stream's resume token there. Every such transaction
writes that one document, so sequence numbers rise in commit order. A record whose
content is unchanged is not written again, so seeing a change twice does no harm.
Summaries have a sequence of their own, with no numbers missing but those of summaries
written again before they were sent, so a gap in the stream means something was missed.

After the commit, each summary written is sent whole on the outlet's stream, and the
state's `sent` moves to it. After a restart, every summary past `sent` is sent again:
summaries are sent at least once, and a reader ignores a sequence it has seen. A reader
that finds a gap reads the summaries past the last sequence it handled.

Redis may take a summary and then lose it: a master that is replaced drops what it
had not yet passed to the new one, and may go on taking writes for some seconds
before it learns it is replaced. So the outlet looks for what it sent (`resend_lost`).
With each heartbeat it looks in the stream for the entries of the summaries sent
since the last look, and when the master has changed or a connection was lost for
those of its last 2000, and sends again any that are gone. As it starts, if the
stream ends before the last summary sent, it sends again from the stream's end. This
asks nothing of the servers but the right to read the stream, and with one Redis
that loses nothing it finds nothing to do. A summary lost from the middle of the
stream just before the outlet itself stops is not found when it starts again: a
reader sees the gap, and reads the summaries past the last sequence it handled.

The outlet writes from when it was first started (`since` in its state), with no
backfill of what rapd3 did before.
"""

import json
import logging
import threading
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING, MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern
from redis.exceptions import NoPermissionError

from rapd3.hub.infrastructure import plainly, redis_in_use, service_beat
from rapd3.outlet.records import (
    KINDS,
    VERSION,
    dataset_record,
    dataset_summary_record,
    job_record,
    summary_record,
)

log = logging.getLogger(__name__)

STREAM = "outlet"  # the summaries, under the installation's prefix
BEAT = "outlet:hb"  # the heartbeat key, under the installation's prefix
SUMMARY = "outlet.summary"
STATE = "outlet"  # the collection of the outlet's state document
STREAM_MAX = 100_000
BEAT_S = 10.0  # how often the heartbeat is set
PLACED = 2000  # summaries whose entry in the stream is remembered, to look for again
HUB_AWAY_S = 60.0  # after the hub's message layer refused the heartbeat: leave it this long
SETTLE_S = 15.0  # after Redis changed master: long enough for every Sentinel to know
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


def _order(entry_id: str) -> tuple[int, ...]:
    """An entry id as its stream orders them: Redis's `<ms>-<seq>`, or a number."""
    return tuple(int(part) for part in entry_id.split("-"))


def message(summary: dict) -> dict:
    """A summary as it is sent: the record itself, its ids as strings."""
    return {name: _plain(value) for name, value in summary.items()}


def _content(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k not in ("seq", "written")}


class Outlet:
    """Follows rapd3's database `source` and writes the outlet's database `target`,
    both on the replica set `client` reaches; summaries and the heartbeat go to `bus`.
    `summaries`: the database that holds the dataset summaries, if not `target`, such as
    the one their reader already uses, on the same replica set (ADR 0019)."""

    def __init__(
        self,
        client: MongoClient,
        source: str,
        target: str,
        bus,
        *,
        summaries: str | None = None,
        stream_max: int = STREAM_MAX,
        beat_s: float = BEAT_S,
        clock=now,
        hub_bus=None,
    ):
        concerns = {
            "write_concern": WriteConcern("majority", j=True),
            "read_concern": ReadConcern("majority"),
        }
        self.client = client
        self.source = client.get_database(source, **concerns)
        self.target = client.get_database(target, **concerns)
        self.summaries = client.get_database(summaries or target, **concerns)
        self.bus = bus
        self.hub_bus = hub_bus  # the hub's message layer, if the summaries go to another
        self.stream_max = stream_max
        self.beat_s = beat_s
        self.clock = clock
        self.behind_s = 0.0
        self._beaten: float | None = None
        self._hub_away_until = 0.0
        self._may_read_stream = True
        # The last summaries sent, as (sequence, entry id): where each went in the stream.
        self._placed: deque[tuple[int, str]] = deque(maxlen=PLACED)
        self._unlooked = 0  # how many of them, the newest, have not been looked for yet
        self._settled_at: float | None = None  # when to look at them all once more
        self._failures = 0  # the message layer's failed tries when they were last looked for
        self._master: tuple | None = None  # its master then, if it is one of several
        self._ask_master_after = 0.0
        self._token_kept: Any = None

    def records(self, kind: str):
        """The collection that holds a kind of record."""
        database = self.summaries if kind == "dataset_summary" else self.target
        return database[KINDS[kind]["collection"]]

    # The outlet's state

    def state(self) -> dict | None:
        return self.target[STATE].find_one({"_id": "state"})

    def prepare(self) -> None:
        """Make the outlet's collections and indexes, as a reader queries them."""
        for kind in KINDS:
            records = self.records(kind)
            records.create_index([("seq", ASCENDING)], unique=True)
            records.create_index([("series_unique_id", ASCENDING)])
            records.create_index([("session_id", ASCENDING), ("seq", ASCENDING)])
            records.create_index([("group", ASCENDING), ("seq", ASCENDING)])
            if kind not in ("dataset", "dataset_summary"):  # theirs is `_id`
                records.create_index([("dataset_id", ASCENDING)])

    def _watch(self, token):
        match = {
            "ns.coll": {"$in": list(WATCHED)},
            "operationType": {"$in": ["insert", "update", "replace"]},
        }
        return self.source.watch([{"$match": match}], resume_after=token, max_await_time_ms=500)

    def open(self):
        """The change stream, from where the outlet left off; the first time, from now.
        Summaries past the last one sent are announced first."""
        state = self.state()
        if state is None:
            stream = self._watch(None)
            first = {
                "_id": "state",
                "since": self.clock(),
                "resume_token": stream.resume_token,
                "seq": 0,
                "summary_seq": 0,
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
        self.resend_lost(starting=True)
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
        then its summary sent. Returns the summaries sent."""
        coll = change["ns"]["coll"]
        key = change["documentKey"]["_id"]
        at = _iso(change.get("wallTime")) or self.clock()
        token = change["_id"]
        with self.client.start_session() as session:
            summaries = session.with_transaction(
                lambda s: self._apply(s, coll, key, at, token),
                read_concern=ReadConcern("snapshot"),
                write_concern=WriteConcern("majority", j=True),
            )
        self._token_kept = token
        self.send(summaries)
        return summaries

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
            dataset_id = key
        elif coll == "jobs":
            job = src.jobs.find_one({"_id": key}, {"dataset_id": 1}, session=s) or {}
            touched, dataset_id = [("job", key)], job.get("dataset_id")
        else:
            result = src.results.find_one({"_id": key}, {"job_id": 1, "dataset_id": 1}, session=s)
            touched, dataset_id = [("result_summary", key)], (result or {}).get("dataset_id")
            if result is not None:
                touched.append(("job", result["job_id"]))
        if dataset_id is not None:
            touched.append(("dataset_summary", dataset_id))
        summaries = []
        for kind, record_id in touched:
            record = self._record(s, kind, record_id, at)
            if record is not None:
                written = self._write(s, kind, record)
                if written is not None and kind == "dataset_summary":
                    summaries.append(message(written))
        self.target[STATE].update_one(
            {"_id": "state"}, {"$set": {"resume_token": token}}, session=s
        )
        return summaries

    def _record(self, s, kind: str, record_id, at: str) -> dict | None:
        src = self.source

        def one(collection: str, value):
            return None if value is None else src[collection].find_one({"_id": value}, session=s)

        if kind == "dataset":
            dataset = one("datasets", record_id)
            return None if dataset is None else dataset_record(dataset)
        if kind == "dataset_summary":
            dataset = one("datasets", record_id)
            if dataset is None:
                return None
            theirs = {"dataset_id": record_id}
            return dataset_summary_record(
                dataset,
                list(src.jobs.find(theirs, session=s)),
                list(src.results.find(theirs, session=s)),
            )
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
        holds the same content; returns it as written, if it was."""
        records = self.records(kind)
        held = records.find_one({"_id": record["_id"]}, session=s)
        if held is not None and _content(held) == record:
            return None
        counter = "summary_seq" if kind == "dataset_summary" else "seq"
        state = self.target[STATE].find_one_and_update(
            {"_id": "state"},
            {"$inc": {counter: 1}},
            return_document=ReturnDocument.AFTER,
            session=s,
        )
        written = {"seq": state[counter], "written": self.clock()}
        doc = {"_id": record["_id"], "v": record["v"], **written} | record
        records.replace_one({"_id": record["_id"]}, doc, upsert=True, session=s)
        return doc

    # Sending

    def send(self, summaries: list[dict]) -> None:
        for summary in summaries:
            entry_id = self.bus.add(
                STREAM,
                SUMMARY,
                summary,
                sender="outlet",
                v=VERSION,
                msg_id=f"outlet-{summary['seq']}",
                maxlen=self.stream_max,
            )
            self._placed.append((summary["seq"], entry_id))
            self._unlooked = min(self._unlooked + 1, PLACED)
        if summaries:
            self.target[STATE].update_one(
                {"_id": "state"}, {"$max": {"sent": summaries[-1]["seq"]}}
            )

    def resend_lost(self, *, starting: bool = False) -> int:
        """Send again the summaries Redis took and no longer holds; how many.

        A user with no right to read the stream is told of once, and nothing is
        looked for after that: the outlet then sends as it did before.
        """
        if not self._may_read_stream:
            return 0
        try:
            return self._lost_from_the_end() if starting else self._lost_since_sent()
        except NoPermissionError:
            self._may_read_stream = False
            log.warning(
                "outlet: this user may not read the stream (XRANGE, XREVRANGE), so "
                "summaries lost in a Redis failover will not be noticed and sent again"
            )
            return 0

    def _lost_from_the_end(self) -> int:
        """As the outlet starts, it remembers nothing of where its summaries went: if
        the stream ends before the last one sent, `sent` moves back to the stream's end
        (by at most `stream_max`, the most the stream keeps) for `announce` to send."""
        state = self.state()
        if state is None or not state["sent"]:
            return 0
        newest = self.bus.last(STREAM)
        held = newest.body.get("seq", 0) if newest is not None else 0
        if held >= state["sent"]:
            return 0
        back = max(held, state["sent"] - self.stream_max)
        log.warning(
            "outlet: the stream ends at summary %d, but %d was sent: Redis lost them; "
            "sending again from %d",
            held,
            state["sent"],
            back + 1,
        )
        self.target[STATE].update_one({"_id": "state"}, {"$set": {"sent": back}})
        return state["sent"] - back

    def _master_now(self) -> tuple | None:
        """Where the message layer's master is, if it is one of several and its
        Sentinels can say. If they are slow to answer, as when one of them hangs, they
        are left alone for a while, so that they do not slow the summaries."""
        ask = getattr(self.bus, "master", None)
        started = time.monotonic()
        if ask is None or started < self._ask_master_after:
            return None
        found = ask()
        if time.monotonic() - started > 1:
            self._ask_master_after = time.monotonic() + HUB_AWAY_S
        return found

    def _lost_since_sent(self) -> int:
        """While it runs, the outlet remembers the entry each of its last summaries
        went into (`_placed`). The ones sent since the last look are looked for; when
        the Sentinels name another master, or a connection was lost, all of them are,
        since an old master may hold for a while what the new one never gets. A summary whose
        entry is gone is sent again, unless a newer one of its dataset has been sent
        since. An entry older than the stream's oldest was trimmed away, not lost.

        All are looked for once more `SETTLE_S` later: while the master changes, a
        Sentinel behind the others may send the first look to the old one, which still
        holds everything."""
        failures, master = getattr(self.bus, "failures", 0), self._master_now()
        moved = None not in (master, self._master) and master != self._master
        changed, now = moved or failures != self._failures, time.monotonic()
        settled = self._settled_at is not None and now >= self._settled_at
        look = len(self._placed) if changed or settled else self._unlooked
        if changed:
            self._settled_at = now + SETTLE_S
        elif settled:
            self._settled_at = None
        self._failures, self._unlooked = failures, 0
        self._master = master or self._master
        if not look:
            return 0
        placed = list(self._placed)[-look:]
        oldest = min((entry_id for _, entry_id in placed), key=_order)
        held = {m.entry_id for m in self.bus.entries_from(STREAM, oldest)}
        gone = [p for p in placed if p[1] not in held]
        if gone:
            first = self.bus.first(STREAM)
            if first is not None:
                gone = [p for p in gone if _order(p[1]) >= _order(first.entry_id)]
        if not gone:
            return 0
        self._placed = deque((p for p in self._placed if p not in gone), maxlen=PLACED)
        seqs = sorted(seq for seq, _ in gone)
        again = self.records("dataset_summary").find({"seq": {"$in": seqs}}).sort("seq", ASCENDING)
        found = [message(summary) for summary in again]
        log.warning(
            "outlet: Redis lost %d summaries it had taken (%d to %d); sending %d again, "
            "the rest having newer ones since",
            len(seqs),
            seqs[0],
            seqs[-1],
            len(found),
        )
        self.send(found)
        return len(found)

    def announce(self) -> list[dict]:
        """Every summary past the last one sent, sent in sequence."""
        state = self.state()
        if state is None:
            return []
        past = self.records("dataset_summary").find({"seq": {"$gt": state["sent"]}})
        found = [message(summary) for summary in past.sort("seq", ASCENDING)]
        if found:
            log.info("outlet: sending %d summaries past %d", len(found), state["sent"])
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
        self.resend_lost()
        state = self.state() or {}
        address = getattr(self.bus, "address", None)
        uses = [redis_in_use(address.hosts)] if address is not None else []
        beat = service_beat(self._details(state), uses=uses) | {
            "at": self.clock(),
            "behind_s": round(self.behind_s, 3),
            "seq": state.get("summary_seq", 0),  # the last summary written, and sent
            "sent": state.get("sent", 0),
            "since": state.get("since"),
        }
        self.bus.set_key(BEAT, json.dumps(beat))
        if self.hub_bus is not None and t >= self._hub_away_until:
            # Only so that the hub can show it: tried once, and left alone for a while
            # after a failure, so a hub whose Redis is away does not slow the summaries.
            try:
                self.hub_bus.set_key(BEAT, json.dumps(beat), once=True)
            except Exception as error:
                self._hub_away_until = t + HUB_AWAY_S
                log.warning("outlet: the hub's message layer: %s", type(error).__name__)
        return beat

    def _details(self, state: dict) -> dict[str, str]:
        """What it does, for the hub's page on what runs where."""
        address = getattr(self.bus, "address", None)
        summaries = self.records("dataset_summary")
        return {
            "follows": self.source.name,
            "summaries in": summaries.full_name,
            "sends to": f"{getattr(self.bus, 'prefix', '')}{STREAM}"
            + (f" on {plainly(address)}" if address is not None else ""),
            "sent": f"{state.get('sent', 0):,} summaries",
            "since": str(state.get("since") or ""),
        }
