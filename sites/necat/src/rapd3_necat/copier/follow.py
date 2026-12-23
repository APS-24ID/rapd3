"""Follow rapd3's events, and copy each finished result.

Two halves, one after the other in one loop. *Taking* keeps each `job.finished` that
has a result in the copier's state and only then acknowledges it. Events are numbered
without gaps, so one already taken is dropped, and those missing, as after a week
stopped, when the stream has let them go, are read from the hub's own log. *Copying*
tries each result that is due. One that fails waits, a minute at first and at most an
hour, while the others go on.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from json import loads

from rapd3.bus import Bus
from rapd3_necat.copier import state as states
from rapd3_necat.copier.config import CopierConfig
from rapd3_necat.copier.folders import NotYet, Refused, file_names, look, place, write
from rapd3_necat.copier.hub import Hub, HubAway
from rapd3_necat.copier.state import State

log = logging.getLogger(__name__)

STREAM = "events"
FIRST_WAIT_S, LONGEST_WAIT_S = 60.0, 3600.0
HUB_WAIT_S = 30.0  # before asking a hub that was away again
AT_ONCE = 10  # results tried between two looks at the stream
BLOCK_S = 1.0


class OtherLog(Exception):
    """The hub's events are not those the copier's state is about."""


class Copier:
    def __init__(
        self, config: CopierConfig, bus: Bus, hub: Hub, state: State, *, dry_run: bool = False
    ):
        """`dry_run`: say what would be written, writing nothing and leaving the stream's
        group alone. Give it a state of its own, in memory."""
        self.config, self.bus, self.hub, self.state = config, bus, hub, state
        self.dry_run = dry_run
        self.started = False
        self._reread = True  # look first at what was delivered and not acknowledged
        self._seen = "0"  # in a dry run, the last entry read
        self._hub_after = 0.0
        self._bus_problem: str | None = None

    # Taking

    def start(self) -> None:
        """Begin at the hub's newest event the first time; after that, take what was
        missed. A dry run begins at the oldest event still on the stream."""
        head, seq = self.hub.head(), self.state.seq
        if self.dry_run:
            pass
        elif seq is None:
            self.state.take(head)
            log.info("first start: copying results that finish from now, after event %d", head)
        elif head < seq:
            raise OtherLog(
                f"the hub's newest event is {head}, but the copier has taken events up to {seq}: "
                f"this is another hub's state, or the hub's database was replaced"
            )
        else:
            self._catch_up(head)
        self.started = True

    def _catch_up(self, upto: int) -> None:
        """Take events from the hub's log until `upto` is taken."""
        while (seq := self.state.seq) < upto:
            events = self.hub.events(seq)
            if not events:
                raise NotYet(f"the hub gives no events after {seq}, though {upto} is recorded")
            log.info("took events %d to %d from the hub's log", seq + 1, events[-1]["seq"])
            self._take(events)

    def _take(self, events: list[dict]) -> None:
        wanted = [
            e
            for e in events
            if e["kind"] == "job.finished"
            and e.get("result_id")
            and e.get("question") in self.config.questions
        ]
        self.state.take(events[-1]["seq"], wanted)

    def take(self, event: dict) -> None:
        seq = self.state.seq
        if seq is None:  # a dry run's first
            seq = event["seq"] - 1
            self.state.take(seq)
        if event["seq"] > seq + 1:
            self._catch_up(event["seq"])
        elif event["seq"] == seq + 1:
            self._take([event])

    def read(self, block_s: float = BLOCK_S) -> None:
        """Take what is new on the stream."""
        if self.dry_run:
            messages = self.bus.entries(STREAM, after=self._seen)
            for m in messages:
                self.take(m.body)
                self._seen = m.entry_id
            return
        group = self.config.group
        messages = self.bus.pending(group, STREAM) if self._reread else []
        self._reread = True  # until all of these are acknowledged
        messages += self.bus.read(group, self.config.consumer, [STREAM], block_s=block_s)
        for m in messages:
            self.take(m.body)
            self.bus.ack(group, STREAM, m.entry_id)
        self._reread = False

    # Copying

    def copy_due(self, stop: threading.Event | None = None) -> None:
        if time.monotonic() < self._hub_after:
            return
        for row in self.state.due(time.time(), AT_ONCE):
            if stop is not None and stop.is_set():
                return
            try:
                self._try(row)
            except HubAway as away:
                self._away(away)
                # Behind the others, in case it is this result the hub fails on.
                self.state.later(row["result_id"], time.time() + HUB_WAIT_S, str(away))
                return

    def _away(self, away: HubAway) -> None:
        log.warning("%s; trying again in %.0f s", away, HUB_WAIT_S)
        self._hub_after = time.monotonic() + HUB_WAIT_S

    def _try(self, row: sqlite3.Row) -> None:
        result_id = row["result_id"]
        try:
            folder = self.copy(loads(row["event"]))
        except HubAway:
            raise
        except Refused as error:
            log.error("result %s is not copied: %s", result_id, error)
            self.state.ended(result_id, states.REFUSED, reason=str(error))
        except Exception as error:
            if not isinstance(error, NotYet):  # a result it cannot read stops no other
                log.exception("result %s: unexpected error", result_id)
            self._failed(row, str(error) or type(error).__name__)
        else:
            self.state.ended(result_id, states.COPIED, folder=folder)

    def _failed(self, row: sqlite3.Row, reason: str) -> None:
        result_id, now = row["result_id"], time.time()
        if now - (row["failing_since"] or now) > self.config.give_up_days * 86400:
            log.error("result %s is given up: %s", result_id, reason)
            self.state.ended(result_id, states.GIVEN_UP, reason=reason)
            return
        wait = min(FIRST_WAIT_S * 2 ** min(row["tries"], 10), LONGEST_WAIT_S)
        log.warning("result %s: %s; trying again in %.0f s", result_id, reason, wait)
        self.state.later(result_id, now + wait, reason, failed_at=now)

    def copy(self, event: dict) -> str:
        """Copy one result, or say what would be: its folder's path."""
        result_id = event["result_id"]
        document = self.hub.result(result_id)
        if not event.get("dataset_id"):
            raise Refused("it has no dataset, so there is no session to put it in")
        dataset = self.hub.dataset(event["dataset_id"])
        location = next((loc for loc in dataset["locations"] if loc["original"]), None)
        if location is None:
            raise Refused("its dataset has no original location")
        storage = self.config.storages.get(location["storage"])
        if storage is None:
            raise Refused(f"its dataset is in storage {location['storage']!r}, not configured here")
        where = place(storage, location["key"], self.config.under, event["pipeline"], event["at"])
        files = document["files"]
        size = sum(f["size"] for f in files)
        if self.dry_run:
            names = file_names(where.run, files)
            folder, there = look(where, result_id)
            if there:
                log.info("result %s: already in %s", result_id, folder)
            else:
                log.info("result %s: would make %s, %d bytes:", result_id, folder, size)
                for f in files:
                    log.info("    %s  %s", f["sha256"], names[f["name"]])
            return folder
        about = {
            "result_id": result_id,
            "record_hash": document["record_hash"],
            "supersedes": document.get("supersedes"),
            "job_id": event["job_id"],
            "question": event["question"],
            "pipeline": event["pipeline"],
            "outcome": event["outcome"],
            "finished": event["at"],
            "dataset_id": event["dataset_id"],
            "data": location["key"],
        }
        folder, there = write(where, about, files, lambda name: self.hub.file(result_id, name))
        if there:
            log.info("result %s: already in %s", result_id, folder)
        else:
            log.info(
                "copied result %s to %s: %d files, %d bytes", result_id, folder, len(files), size
            )
        return folder

    # Both

    def step(self, stop: threading.Event, block_s: float = BLOCK_S) -> None:
        """Take what is new, then copy what is due. A fault in taking leaves the results
        already taken to be copied."""
        try:
            waiting = time.monotonic() < self._hub_after
            if waiting:  # events keep on the stream, and nothing could be copied
                stop.wait(block_s)
            elif not self.started:
                self.start()
            if self.started and not waiting:
                self.read(block_s)
            self._bus_problem = None
        except OtherLog:
            raise
        except HubAway as away:
            self._away(away)
        except Exception as error:
            problem = f"{type(error).__name__}: {error}"
            if problem != self._bus_problem:  # said once, not every few seconds
                log.warning("cannot read rapd3's events (%s); trying again", problem)
            self._bus_problem = problem
            stop.wait(block_s)
        self.copy_due(stop)
        if self.dry_run:  # it reads without waiting
            stop.wait(block_s)

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self.step(stop)
