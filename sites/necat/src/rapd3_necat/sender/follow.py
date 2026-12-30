"""Follow the beamline's streams under the sender's own consumer group.

With a `[rapd3]` target in the site file, each signal is added to rapd3's own
`signals` stream before the entry is logged and acknowledged, under the entry's
fixed message id: a crash in between means the entry is read and sent again, and
the hub drops what it already has. Without one, the sender only reads and logs.
On the beamline's Redis it does three things
that change state, all inside its own consumer group, so other readers such as
RAPD 2's monitors keep their positions and pending lists:

- `XGROUP CREATE` once per stream, never with `MKSTREAM`: a stream that does not
  exist yet is waited for, not made.
- `XREADGROUP`, which moves the group's position and records the entry as pending.
- `XACK`, once the entry's line is safely in the log.

After a restart it first reads its own pending entries, so an entry read but not
logged is read again rather than lost.

With Sentinel, the sender asks the sentinels for the master and reads only from
it, since `XREADGROUP` and `XACK` change the group. On a failover the client
raises a connection error, the sender reconnects through the sentinels and
re-reads its pending entries. Replication is asynchronous, so the new master may
lack the last acknowledgements and deliver those entries again: an entry already
logged is logged again marked `redelivered`, and changes nothing the sender
remembers about its collection.

rapd3's own Redis may change master too, and drop the last signals it took: the
sender sends those of the last minutes again (`Follower.resend_lost`).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import redis
from redis.sentinel import Sentinel

from rapd3.hub.infrastructure import BEAT_S, SENDER_BEAT, redis_in_use, service_beat
from rapd3_necat.sender.config import SenderConfig, StreamConfig
from rapd3_necat.sender.entrylog import EntryLog
from rapd3_necat.sender.interpret import (
    FilesEntry,
    Reading,
    Waiting,
    entry_values,
    files_entry,
    find_master,
    interpret,
    lookup,
    message_id,
    picture_entry,
    record_id_of,
    settle,
    with_master,
)
from rapd3_necat.sender.pictures import CannotRead, read_file, signal_of
from rapd3_necat.sender.pictures import Waiting as WaitingPicture
from rapd3_necat.sender.records import RecordMemory

log = logging.getLogger(__name__)

MAX_BACKOFF_S = 60.0
BEAT_AWAY_S = 60.0  # after the heartbeat could not be set: leave it this long
SEEN_LIMIT = 200_000  # entry ids remembered to recognise a redelivery

# Signals sent this recently are sent again when rapd3's Redis changes master: longer than
# an old master can go on taking writes that the new one never gets.
RESEND_S = 600.0
RECENT_LIMIT = 10_000  # signals remembered for it
ASK_MASTER_S = 5.0  # between questions to the Sentinels
SETTLE_S = 15.0  # after a change of master: long enough for every Sentinel to know
SENTINELS_SLOW_S = 60.0  # after they were slow to answer: leave them this long

ANNOUNCED_LIMIT = 1000  # series whose files were announced before their end was seen

REDELIVERED = "already logged; delivered again (after a failover or a crash before XACK)"


class TargetAway(redis.ConnectionError):
    """A signal could not be sent: rapd3's own Redis is away or refuses it, not the
    beamline's."""


def connect(config: SenderConfig) -> redis.Redis:
    """A client for the master: one fixed server, or the one the sentinels name."""
    options = {
        "username": config.redis_username,
        "password": config.password(),
        "decode_responses": True,
        # Longer than a blocking read, so a quiet stream is not taken for a lost link.
        "socket_timeout": config.block_ms / 1000 + 10,
        "socket_connect_timeout": 10,
    }
    if not config.sentinels:
        return redis.Redis.from_url(config.redis_url, **options)
    sentinel = Sentinel(
        list(config.sentinels),
        sentinel_kwargs={
            "username": config.sentinel_username,
            "password": config.sentinel_password(),
            "socket_timeout": 5,
            "socket_connect_timeout": 5,
        },
    )
    return sentinel.master_for(config.service, **options)


def _order(entry_id: str) -> tuple[int, ...]:
    """A stream id as Redis orders them: its milliseconds, then its sequence."""
    return tuple(int(part) for part in entry_id.split("-"))


def _put(record: dict[str, Any], reading: Reading) -> None:
    """What was made of an entry, as its line in the log holds it."""
    if reading.carried:
        record["carried"] = reading.carried
    if reading.signal is not None:
        record["signal"] = reading.signal
    if reading.no_signal is not None:
        record["no_signal"] = reading.no_signal
    if reading.problems:
        record["problems"] = reading.problems
    if reading.notes:
        record["notes"] = reading.notes
    if reading.waiting is not None:
        record["waiting"] = reading.waiting.as_dict()


class Follower:
    def __init__(
        self,
        client: redis.Redis,
        config: SenderConfig,
        entry_log: EntryLog,
        memory: RecordMemory | None = None,
        target=None,
    ):
        """`target`: rapd3's message layer (a `rapd3.bus.Bus`), to send signals to."""
        self.client = client
        self.config = config
        self.log = entry_log
        self.memory = memory if memory is not None else RecordMemory()
        self.seen: OrderedDict[tuple[str, str], None] = OrderedDict()  # entries logged
        self.streams = {s.name: s for s in config.streams}
        self.ready: set[str] = set()  # streams whose group exists
        self.had: set[str] = set()  # streams whose group this sender has seen exist
        self.newest: dict[str, str] = {}  # by stream: the newest entry logged
        self._waiting_logged: set[str] = set()
        self.entries_logged = 0
        self.target = target
        self.signals_sent = 0
        self.waiting: dict[str, Waiting] = {}  # by msg_id: signals held for their file
        # Files announced for a series whose signal is not held: a point's, before the
        # next one is armed.
        self.announced: OrderedDict[str, FilesEntry] = OrderedDict()
        # Pictures to be sent, by stream and entry: only once the entries read are done with
        self.pictures: OrderedDict[tuple[str, str], WaitingPicture] = OrderedDict()
        self.pictures_sent = self.pictures_given_up = 0
        self.last_entry: str | None = None  # when the newest entry was read
        self._beaten: float | None = None
        self._beat_away_until = 0.0
        self._beat_refused = False
        # Signals sent, and when: a new master may lack the last ones (`resend_lost`).
        self.recent: deque[tuple[float, dict[str, Any]]] = deque(maxlen=RECENT_LIMIT)
        self._master: tuple | None = None  # of rapd3's Redis, as last heard
        self._failures = 0  # its failed tries when last looked at
        self._ask_master_after = 0.0
        self._settled_at: float | None = None  # when to send them once more

    # Groups

    def ensure_groups(self) -> None:
        """Create the sender's group on each stream that exists and lacks it.

        A stream that did not exist when the sender first looked holds only entries
        written since, so its group starts at the stream's first entry.

        A group this sender has seen and that is gone, deleted or lost by Redis in a
        failover, is made again just after the newest entry logged, so that nothing
        written meanwhile is passed over, as starting at new entries would.
        """
        for name in self.streams:
            if name in self.ready:
                continue
            appeared = name in self._waiting_logged
            start = "0" if self.config.start == "all" or appeared else "$"
            lost = name in self.had and name in self.newest
            if lost:
                start = self.newest[name]
            try:
                self.client.xgroup_create(name, self.config.group, id=start)
                if lost:
                    log.warning(
                        "group %s on %s was gone; made again after %s, the newest entry logged",
                        self.config.group,
                        name,
                        start,
                    )
                else:
                    log.info("created group %s on %s at %s", self.config.group, name, start)
            except redis.ResponseError as e:
                message = str(e)
                if message.startswith("BUSYGROUP"):
                    log.info("group %s already on %s", self.config.group, name)
                elif "requires the key to exist" in message:
                    if name not in self._waiting_logged:
                        log.warning("stream %s does not exist yet; waiting for it", name)
                        self._waiting_logged.add(name)
                    continue
                else:
                    raise
            self.ready.add(name)
            self.had.add(name)
            self._waiting_logged.discard(name)

    # Reading

    def _read(self, position: str, block: int | None) -> list[tuple[str, list]]:
        if not self.ready:
            return []
        try:
            return (
                self.client.xreadgroup(
                    self.config.group,
                    self.config.consumer,
                    {name: position for name in sorted(self.ready)},
                    count=self.config.count,
                    block=block,
                )
                or []
            )
        except redis.ResponseError as e:
            if str(e).startswith("NOGROUP"):
                # The group or the stream was deleted; make it again on the next pass.
                log.warning("group missing (%s); creating it again", e)
                self.ready.clear()
                return []
            raise

    def handle(self, stream: str, entries: list[tuple[str, dict[str, str] | None]]) -> None:
        """Log each entry, make the log durable, then acknowledge them."""
        config = self.streams[stream]
        ids = []
        for entry_id, fields in entries:
            record = self.record(config, entry_id, fields)
            self._send(record)
            self.log.write(record)
            self._saw(stream, entry_id)
            ids.append(entry_id)
            # Only now that its signal is sent and logged is the held one let go: were
            # it forgotten before a send that fails, the entry, read again, would find
            # nothing held and the collection's end would never be sent.
            self.waiting.pop(record.get("settles"), None)
            if "waiting" in record:
                held = Waiting.from_dict(stream, entry_id, record["waiting"])
                self.waiting[held.signal["msg_id"]] = held
            if "picture" in record:
                self._await_picture(config, entry_id, fields)
        self.log.sync()
        self.client.xack(stream, self.config.group, *ids)
        self.entries_logged += len(ids)
        if ids:
            self.last_entry = datetime.now(UTC).isoformat(timespec="seconds")

    def _await_picture(self, stream: StreamConfig, entry_id: str, fields: dict[str, str]) -> None:
        values = entry_values(fields, self.config.payload)
        self.pictures[(stream.name, entry_id)] = WaitingPicture(
            entry=picture_entry(self.config, stream, entry_id, values),
            msg_id=message_id(stream.name, entry_id),
            sender=f"sender:{stream.beamline}",
        )

    def send_pictures(self) -> None:
        """Send each waiting picture whose file can be read. One that cannot is tried again
        a while later, a set number of times, and then given up: a picture never holds up
        a signal, nor the entry that names it. Each outcome is logged under its entry."""
        done = False
        for key, waiting in list(self.pictures.items()):
            if time.monotonic() < waiting.after:
                continue
            path, said = waiting.entry.path, self.config.pictures
            record = {"stream": key[0], "id": key[1], "held": True}
            try:
                data = read_file(path, self.config.storage_root)
            except CannotRead as error:
                waiting.tries += 1
                waiting.after = time.monotonic() + said.every_s
                if waiting.tries < said.tries:
                    continue
                self.pictures_given_up += 1
                record["picture"] = {"given_up": str(error), "tries": waiting.tries}
                log.warning("picture %s given up after %d tries: %s", path, waiting.tries, error)
            else:
                signal = signal_of(waiting, data, datetime.now(UTC))
                sent = self._add(signal)
                self.recent.append((time.monotonic(), signal))
                self.pictures_sent += 1
                record["picture"] = {"sent": sent, "bytes": len(data)}
            self.log.write(record)
            del self.pictures[key]
            done = True
        if done:
            self.log.sync()

    def _send(self, record: dict[str, Any]) -> None:
        signal = record.get("signal")
        if signal is not None and self.target is not None:
            record["sent"] = self._add(signal)
            self.recent.append((time.monotonic(), signal))
            self.signals_sent += 1

    def _add(self, signal: dict[str, Any]) -> str:
        try:
            return self.target.add(
                "signals",
                signal["type"],
                signal["body"],
                sender=signal["from"],
                v=signal["v"],
                msg_id=signal["msg_id"],
            )
        except redis.RedisError as e:  # away, or refusing this user
            raise TargetAway(f"rapd3's Redis: {e}") from e

    def resend_lost(self) -> int:
        """Send the last signals again if rapd3's Redis has another master, or a
        connection to it was lost; how many.

        Replication is asynchronous, and an old master may take writes for some seconds
        after another has replaced it: the new one never gets them. Which ones cannot be
        asked, as the sender may only add, and need not be: the hub drops a signal
        whose state the dataset is already past. They go in the order they were sent,
        and once more `SETTLE_S` later: while the master changes, a Sentinel behind the
        others may send the first round to the old one.
        """
        if self.target is None:
            return 0
        now = time.monotonic()
        while self.recent and now - self.recent[0][0] > RESEND_S:
            self.recent.popleft()
        failures, master = getattr(self.target, "failures", 0), self._master_now()
        moved = None not in (master, self._master) and master != self._master
        changed = moved or failures != self._failures
        settled = self._settled_at is not None and now >= self._settled_at
        again = list(self.recent) if changed or settled else []
        for _, signal in again:
            self._add(signal)
        # Only now: had one failed, they would all be owed still.
        self._failures, self._master = failures, master or self._master
        if changed or settled:
            self._settled_at = now + SETTLE_S if changed else None
        if again:
            why = f"has a new master, {master[0]}:{master[1]}" if moved else "was away"
            why = why if changed else "has settled"
            log.warning("rapd3's Redis %s: sent the last %d signals again", why, len(again))
        return len(again)

    def _master_now(self) -> tuple | None:
        """Where the master of rapd3's Redis is, asked every few seconds if there are
        Sentinels to ask; None if not asked, or if they cannot say."""
        ask, started = getattr(self.target, "master", None), time.monotonic()
        if ask is None or started < self._ask_master_after:
            return None
        found, ended = ask(), time.monotonic()
        self._ask_master_after = ended + (SENTINELS_SLOW_S if ended - started > 1 else ASK_MASTER_S)
        return found

    def look_again(self, now: datetime | None = None) -> None:
        """Send each held signal whose master file is now written; give up on those
        whose time is past. Each outcome is logged under the entry that held it."""
        now = now or datetime.now(UTC)
        done = False
        for msg_id, held in list(self.waiting.items()):
            record: dict[str, Any] = {"stream": held.stream, "id": held.entry_id, "held": True}
            if held.for_files:
                if now <= held.until:
                    continue
                reading = settle(self.config, held, None, now)
                if reading.waiting is not None:
                    held = self.waiting[msg_id] = reading.waiting
                else:
                    _put(record, reading)
                    self._send(record)
                    self.log.write(record)
                    del self.waiting[msg_id]
                    done = True
                    continue
            master = find_master(held.search, held.series_unique_id) if held.search else None
            if master is not None:
                signal = held.signal
                problems = with_master(self.config, signal, master)
                record["signal"] = signal
                if problems:
                    record["problems"] = problems
                self._send(record)
            elif now > held.until:
                record["no_signal"] = (
                    f"master file of series {held.series_unique_id} not found in {held.search}"
                )
            else:
                continue
            self.log.write(record)
            del self.waiting[msg_id]
            done = True
        if done:
            self.log.sync()

    def record(
        self, stream: StreamConfig, entry_id: str, fields: dict[str, str] | None
    ) -> dict[str, Any]:
        record: dict[str, Any] = {"stream": stream.name, "id": entry_id}
        if (stream.name, entry_id) in self.seen:
            record["fields"] = fields or None
            record["redelivered"] = True
            record["no_signal"] = REDELIVERED
            log.warning("%s %s delivered again; logged before", stream.name, entry_id)
            return record
        if not fields:
            # A pending entry whose data the stream has since trimmed away.
            record["fields"] = None
            record["no_signal"] = "entry trimmed from the stream before it was logged"
            log.warning("%s %s was trimmed before it was logged", stream.name, entry_id)
            return record
        record["fields"] = fields
        record_id = record_id_of(self.config, fields)
        earlier, started = self.memory.earlier(record_id) if record_id else ({}, None)
        reading = interpret(
            self.config, stream, entry_id, fields, datetime.now(UTC), earlier, started
        )
        if reading.files is not None:
            return self._files(record, reading)
        if reading.picture is not None:
            _put(record, reading)
            if reading.picture.problem is None and self.target is not None:
                record["picture"] = {"waiting": True}
            return record
        if record_id:
            self.memory.remember(record_id, reading.values, reading.state, unknown=reading.unknown)
        if reading.waiting is not None and reading.waiting.for_files:
            files = self.announced.pop(reading.waiting.series_unique_id, None)
            if files is not None:  # they were announced before the end was seen
                done = settle(self.config, reading.waiting, files, datetime.now(UTC))
                done.carried, done.problems = reading.carried, reading.problems + done.problems
                reading = done
        _put(record, reading)
        return record

    def _files(self, record: dict[str, Any], reading: Reading) -> dict[str, Any]:
        """An entry on a series' files: it settles the signal held for that series."""
        files = reading.files
        held = self._held_for(files.series_unique_id)
        if held is None:
            self._announce(files)
            _put(record, reading)
            return record
        msg_id = held.signal["msg_id"]
        record["settles"] = msg_id  # `handle` lets go of it once the signal is sent
        _put(record, settle(self.config, held, files, datetime.now(UTC)))
        return record

    def _held_for(self, series: str) -> Waiting | None:
        return next((h for h in self.waiting.values() if h.series_unique_id == series), None)

    def _announce(self, files: FilesEntry) -> None:
        if files.series_unique_id:
            self.announced[files.series_unique_id] = files
            while len(self.announced) > ANNOUNCED_LIMIT:
                self.announced.popitem(last=False)

    def _saw(self, stream: str, entry_id: str) -> None:
        if _order(entry_id) > _order(self.newest.get(stream, "0-0")):
            self.newest[stream] = entry_id
        self.seen[(stream, entry_id)] = None
        while len(self.seen) > SEEN_LIMIT:
            self.seen.popitem(last=False)

    def recall(self, records: Iterable[dict[str, Any]]) -> None:
        """Rebuild what the sender knew from earlier log lines, oldest first.

        Without it, a restart in the middle of a collection would give a `success`
        with no directory or sample name, and an entry delivered again after a
        failover would look new.
        """
        for record in records:
            fields = record.get("fields")
            if record.get("stream") not in self.streams or record.get("redelivered"):
                continue
            said = record.get("picture") or {}
            if record.get("held") and said:  # a picture sent or given up
                self.pictures.pop((record["stream"], record["id"]), None)
                continue
            if record.get("held"):
                # A held signal sent or given up: no longer waiting.
                msg_id = (record.get("signal") or {}).get("msg_id")
                for key, held in list(self.waiting.items()):
                    if key == msg_id or (held.stream, held.entry_id) == (
                        record["stream"],
                        record["id"],
                    ):
                        del self.waiting[key]
                continue
            self.waiting.pop(record.get("settles"), None)
            if "waiting" in record:
                held = Waiting.from_dict(record["stream"], record["id"], record["waiting"])
                self.waiting[held.signal["msg_id"]] = held
            self._saw(record["stream"], record["id"])
            if not fields:
                continue
            try:
                values = entry_values(fields, self.config.payload)
            except ValueError:
                continue
            stream = self.streams[record["stream"]]
            if picture_entry(self.config, stream, record["id"], values) is not None:
                if said and self.target is not None:
                    self._await_picture(stream, record["id"], fields)
                continue
            files = files_entry(self.config, values)
            if files is not None:
                if "settles" not in record:
                    self._announce(files)
                continue
            record_id = record_id_of(self.config, fields)
            if not record_id:
                continue
            # The entry's own status, not its signal's: that may be the end of a point
            # whose record goes on.
            status = self.config.fields.get("state")
            raw = lookup(values, status) if status else None
            state = stream.state or self.config.states.get(str(raw))
            unknown = raw is not None and state is None
            self.memory.remember(record_id, values, state, unknown=unknown)

    def drain_pending(self) -> None:
        """Read this consumer's entries that were delivered but never acknowledged."""
        while True:
            batches = self._read("0", block=None)
            pending = [(stream, entries) for stream, entries in batches if entries]
            if not pending:
                return
            for stream, entries in pending:
                log.info("re-reading %d pending entries from %s", len(entries), stream)
                self.handle(stream, entries)

    def step(self) -> None:
        """One blocking read of new entries, then a look for held signals' files."""
        self.ensure_groups()
        if self.ready:
            # Held signals are looked for at least every few seconds.
            held = self.waiting or self.pictures
            block = min(self.config.block_ms, 2000) if held else self.config.block_ms
            for stream, entries in self._read(">", block=block):
                if entries:
                    self.handle(stream, entries)
        if self.waiting:
            self.look_again()
        if self.pictures:
            self.send_pictures()

    def beat(self, problem: str | None = None) -> None:
        """Say in rapd3's message layer, at most every few seconds, that the sender is
        running, where, and what it follows, for the hub to show. It is only shown, so
        a failure changes nothing; a user with no right to set it is asked once."""
        if self.target is None or self._beat_refused:
            return
        t = time.monotonic()
        if self._beaten is not None and t - self._beaten < BEAT_S:
            return
        if t < self._beat_away_until:
            return
        self._beaten = t
        config = self.config
        at = ", ".join(f"{h}:{p}" for h, p in config.sentinels)
        waiting_for = sorted(set(self.streams) - self.ready)
        details = {
            "follows": ", ".join(sorted(self.ready)) or "nothing yet",
            "on": f"{config.service}, through Sentinel at {at}" if at else "the beamline's Redis",
            "sends to": f"{self.target.prefix}signals",
            "last entry": self.last_entry or "none since it started",
            "since it started": f"{self.entries_logged:,} entries, {self.signals_sent:,} signals",
        }
        if waiting_for:
            details["not there yet"] = ", ".join(waiting_for)
        if self.waiting:
            details["collections held for their files"] = str(len(self.waiting))
        if self.config.pictures.ready:
            details["pictures since it started"] = f"{self.pictures_sent:,} sent" + (
                f", {self.pictures_given_up:,} could not be read" if self.pictures_given_up else ""
            )
        try:
            uses = [redis_in_use(config.sentinels)] if config.sentinels else []
            beat = service_beat(details, problem=problem, uses=uses)
            # Tried once: reading the beamline's streams must not wait on it.
            self.target.set_key(SENDER_BEAT, json.dumps(beat), once=True)
        except redis.exceptions.NoPermissionError:
            self._beat_refused = True
            log.info("this user may not set the sender's heartbeat; the hub will not show it")
        except Exception as e:
            self._beat_away_until = t + BEAT_AWAY_S
            log.warning("could not set the heartbeat: %s", type(e).__name__)

    def run(self, stop: threading.Event) -> None:
        """Follow the streams until `stop` is set, riding out lost connections."""
        backoff = 1.0
        drained = False
        while not stop.is_set():
            try:
                self.ensure_groups()
                if not drained:
                    self.drain_pending()
                    drained = True
                self.beat()
                self.resend_lost()
                if not self.ready:
                    self.look_again()
                    self.send_pictures()
                    stop.wait(self.config.block_ms / 1000)
                    continue
                self.step()
                backoff = 1.0
            except TargetAway as e:
                # The entry is neither logged nor acknowledged: it is read again below,
                # with the beamline's pending entries, and its signal sent then.
                log.warning("could not send a signal (%s); retrying in %.0f s", e, backoff)
                stop.wait(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                drained = False
            except (redis.ConnectionError, redis.TimeoutError) as e:
                log.warning("lost the beamline's Redis (%s); retrying in %.0f s", e, backoff)
                self.beat("cannot reach the beamline's Redis")
                stop.wait(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                drained = False
                self.ready.clear()
            except redis.ResponseError as e:
                # A master that has become a replica, or one that does not know this
                # user's rights: nothing a restart would mend, so it is said and
                # tried again, with the heartbeat showing it.
                log.error("the beamline's Redis refused (%s); retrying in %.0f s", e, backoff)
                self.beat(f"the beamline's Redis refused: {type(e).__name__}")
                stop.wait(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                drained = False
                self.ready.clear()
