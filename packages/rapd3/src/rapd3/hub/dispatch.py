"""The hub's side of the message layer: reading workers' reports, giving out jobs.

One `tick` does, in order (signalling note, sections 6 to 9):

1. Reads every worker's `worker-events:<worker>` through group `hub` and acts on
   each report, then acknowledges it and trims the stream behind it.
2. Checks heartbeats: a running job whose worker's `hb:<worker>` key has gone, or
   names another job, is lost, and queued again or ended.
3. Sends `job.cancel` for jobs being cancelled or past their time limit, and ends
   them without the worker if it does not answer in time.
4. Offers each job that can start to the best idle worker that qualifies: it takes
   the pipeline, reads the storage location of the job's dataset, and accepts the
   job's priority. Lowest rank first, then the one idle longest.

Every event the hub records also goes onto the `events` stream.

A job that no free worker can take is left queued, with why kept on the job and
sent as `job.waiting` when the reason changes: workers that take it are busy or
offline, or none in the pool can, with each worker's reason. A worker's program
versions changing, or falling below a pipeline's minimum, is a
`pool.versions_changed` event for staff.

A job at or above the hold priority waits up to its pipeline's hold time for a
busy worker of the best rank before going to a worse-ranked one (ADR 0006).

Not yet here: a site's own minimum versions,
a worker's paused pipelines, and resending events after a crash between the
store and the stream (section 14, item 2).
"""

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from rapd3.bus import Bus, Message
from rapd3.hub.errors import HubError, StaleReport
from rapd3.hub.files import PROJECTS, resolve
from rapd3.hub.hub import ANSWERS, INTERRUPTED, Hub
from rapd3.hub.models import Job
from rapd3.hub.signals import SIGNAL_TYPE
from rapd3.picture import SIGNAL_TYPE as PICTURE
from rapd3.runner.pipeline import reads_images

log = logging.getLogger(__name__)

GROUP = "hub"
SIGNALS = "signals"
SENDER = "hub"
TIME_LIMIT = "time limit"


def _order(entry_id: str) -> tuple[int, ...]:
    """An entry id as the message layer orders them, across its streams: Redis's
    `<ms>-<seq>`, by the server's clock, or the local back end's number."""
    return tuple(int(part) for part in entry_id.split("-"))


class Dispatcher:
    def __init__(
        self,
        hub: Hub,
        bus: Bus,
        *,
        storages: dict[str, Path],
        files_root: Path | None = None,
        holds: dict[str, float] | None = None,
        hold_priority: int = 0,
        expiry_s: float = 15.0,
        cancel_grace_s: float = 30.0,
        retries: int = 1,
        events_kept_s: float = 7 * 86400.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.hub, self.bus = hub, bus
        self.storages = {name: Path(root) for name, root in storages.items()}
        self.files_root = Path(files_root) if files_root else None
        self.holds, self.hold_priority = dict(holds or {}), hold_priority
        self.held_since: dict[str, float] = {}  # job id: when it was first held
        self.expiry_s, self.cancel_grace_s, self.retries = expiry_s, cancel_grace_s, retries
        self.clock = clock
        self.started = clock()
        self.offered: dict[str, float] = {}  # job id: when its offer went out
        self.offer_ids: dict[str, str] = {}  # job id: its offer's entry in the worker's stream
        self.cancel_sent: dict[str, float] = {}
        self.timed_out: set[str] = set()
        self.events_kept_s, self.events_trimmed = events_kept_s, None
        self.anticipations_checked: float | None = None
        self.recovered = False
        hub.listeners.append(self._publish)

    def _publish(self, event: dict) -> None:
        self.bus.add("events", f"event.{event['kind']}", event, sender=SENDER)

    # The loop

    def serve(self, stop: threading.Event, *, block_s: float = 0.5) -> None:
        while not stop.is_set():
            try:
                self.tick(block_s=block_s)
            except Exception:
                log.exception("the hub's loop failed; carrying on")
                stop.wait(1)

    def tick(self, *, block_s: float = 0) -> int:
        try:
            handled = self.read_reports(block_s=block_s)
        except Exception:
            # Messages read with the one that failed were delivered and not acted on:
            # no later read gives them, so the next tick reads what is pending again.
            self.recovered = False
            raise
        self.check_heartbeats()
        self.check_cancels()
        self.assign()
        self.trim_events()
        self.expire_anticipations()
        return handled

    def forgive(self) -> None:
        """Judge no heartbeat for one expiry period, as after the hub's own restart:
        the message layer was away, and workers need time to beat again."""
        self.started = self.clock()

    def expire_anticipations(self) -> None:
        """Every half minute, withdraw anticipated datasets whose time has passed."""
        now = self.clock()
        if self.anticipations_checked is not None and now - self.anticipations_checked < 30:
            return
        self.anticipations_checked = now
        self.hub.expire_anticipations()

    def trim_events(self) -> None:
        """Once an hour, drop `events` entries older than a week (signalling note,
        section 11): the hub's table keeps them all, served by `GET /events`."""
        now = self.clock()
        if self.events_trimmed is not None and now - self.events_trimmed < 3600:
            return
        self.events_trimmed = now
        removed = self.bus.trim_older("events", self.events_kept_s)
        if removed:
            log.info("trimmed %d events older than %.0f s", removed, self.events_kept_s)

    # 1. Reports

    def read_reports(self, *, block_s: float = 0) -> int:
        """Workers' reports, and senders' signals: one read, so neither waits."""
        streams = [SIGNALS] + [f"worker-events:{w.name}" for w in self.hub.workers()]
        if not self.recovered:
            # Read before a restart, or before a failure of this loop, but never
            # acknowledged: act on them again, which is safe, since every handler can
            # be repeated (signalling note, 14.3).
            again = [m for stream in streams for m in self.bus.pending(GROUP, stream)]
            if again:
                log.info("acting again on %d messages read and not acknowledged", len(again))
            for message in again:
                self.act(message)
            self.recovered = True
        messages = self.bus.read(GROUP, GROUP, streams, block_s=block_s)
        for message in messages:
            self.act(message)
        return len(messages)

    def act(self, message: Message) -> None:
        """Act on one message from a sender or a worker, then acknowledge it."""
        if message.stream == SIGNALS:
            self.signal(message)
        else:
            worker = message.stream.removeprefix("worker-events:")
            try:
                self.handle(worker, message)
            except StaleReport:
                body = message.body
                if message.type.startswith("job.") and message.type != "job.cancel":
                    self._control(
                        worker,
                        "job.cancel",
                        {
                            "job_id": body.get("job_id"),
                            "attempt": body.get("attempt"),
                            "reason": "no longer yours",
                        },
                    )
            except HubError as error:
                log.warning("report %s from %s not acted on: %s", message.type, worker, error)
            self.bus.ack(GROUP, message.stream, message.entry_id)
            self.bus.trim(message.stream, message.entry_id)

    def signal(self, message: Message) -> None:
        """Act on a sender's signal, then acknowledge it and trim it away: the hub's
        record and events keep what it did (signalling note, section 3)."""
        act = {SIGNAL_TYPE: self.hub.receive_signal, PICTURE: self.hub.pictures.receive}
        if message.type not in act:
            log.warning("unknown message %s v%s on signals", message.type, message.v)
        else:
            try:
                done = act[message.type](message.body, sender=message.sender, msg_id=message.msg_id)
                log.info("signal from %s: %s", message.sender, done)
            except Exception:  # one bad signal must not stop the others
                log.exception("signal %s from %s not acted on", message.msg_id, message.sender)
        self.bus.ack(GROUP, SIGNALS, message.entry_id)
        self.bus.trim(SIGNALS, message.entry_id)

    def handle(self, worker: str, message: Message) -> None:
        """Act on one report. Safe to repeat: a report may be delivered again."""
        body = message.body
        match message.type:
            case "worker.ready":
                self._ready(worker, body, message.entry_id)
            case "worker.stopping":
                held = self.hub.worker(worker).job_id
                if held and body.get("giving_up"):
                    self._lose(self.hub.job(held), "its worker stopped")
                self.hub.set_worker(worker, "offline")
            case "job.claimed":
                self.hub.held(body["job_id"], body["attempt"], worker)
            case "job.refused":
                job = self.hub.held(body["job_id"], body["attempt"], worker)
                self._lose(job, f"refused by {worker}: {body.get('reason')}")
            case "job.progress":
                self.hub.record_step(
                    body["job_id"],
                    body["attempt"],
                    worker,
                    body["step"],
                    body.get("status", "finished"),
                    body.get("summary_partial"),
                )
            case "job.finished":
                self._finished(worker, body)
            case _:
                log.warning("unknown report %s v%s from %s", message.type, message.v, worker)

    def _ready(self, worker: str, body: dict, entry_id: str | None = None) -> None:
        for gone in body.get("abandoned", []):
            job = self.hub.job(gone["job_id"])
            if job.state == "running" and job.worker == worker and job.attempt == gone["attempt"]:
                self._lose(job, f"{worker} restarted while running it")
        held = self.hub.worker(worker).job_id
        if held:
            job = self.hub.job(held)
            if job.state == "running" and job.worker == worker:
                offer = self.offer_ids.get(job.id)
                if entry_id and offer and _order(entry_id) < _order(offer):
                    # Said before the job's offer went out, and only read now: it says
                    # nothing of that job, which the worker has yet to take.
                    log.info("%s said it was ready before job %s was offered", worker, job.id)
                    return
                self._lose(job, f"{worker} said it was ready while holding it")
        before = self.hub.worker(worker).ready
        self.hub.set_worker(worker, "idle", ready=body)
        self._versions(worker, before, body)

    def _versions(self, worker: str, before: dict | None, now: dict) -> None:
        """A worker's programs changed, or one is below a pipeline's minimum: tell staff."""
        old = ((before or {}).get("has") or {}).get("programs") or {}
        new = (now.get("has") or {}).get("programs") or {}
        changes = [
            {
                "program": p,
                "old": (old.get(p) or {}).get("version"),
                "new": (new.get(p) or {}).get("version"),
            }
            for p in sorted(set(old) | set(new))
            if before is not None
            and (old.get(p) or {}).get("version") != (new.get(p) or {}).get("version")
        ]
        below = {k: v for k, v in (now.get("cannot") or {}).items() if " is below " in v}
        was_below = {
            k: v for k, v in ((before or {}).get("cannot") or {}).items() if " is below " in v
        }
        if changes or below != was_below:
            self.hub.record_event(
                "pool.versions_changed", worker=worker, changes=changes, below_minimum=below
            )

    def _finished(self, worker: str, body: dict) -> None:
        job_id, attempt, outcome = body["job_id"], body["attempt"], body["outcome"]
        step, reason = body.get("step"), body.get("reason")
        if outcome == INTERRUPTED:
            self._interrupted(worker, job_id, attempt, reason or "the worker stopped")
            return
        if outcome == "cancelled" and job_id in self.timed_out:
            outcome, reason = "failed", TIME_LIMIT
        document = body.get("document")
        files = self._files(document) if outcome in ANSWERS and document else None
        job = self.hub.finish_job(
            job_id,
            attempt,
            worker,
            outcome,
            document=document,
            files=files,
            step=step,
            reason=reason,
        )
        self.timed_out.discard(job_id)
        self.cancel_sent.pop(job_id, None)
        self.offered.pop(job_id, None)
        self.offer_ids.pop(job_id, None)
        self._control(worker, "job.recorded", {"job_id": job.id, "attempt": job.attempt})

    def _interrupted(self, worker: str, job_id: str, attempt: int, why: str) -> None:
        """A worker stopped while running a job: queue it again as a new attempt.

        The job did nothing wrong, so this does not count against its retries. The
        attempt is recorded as lost and queued again, as one whose worker stopped
        answering is; a repeated report of it, once it is queued, is only answered.
        """
        job = self.hub.job(job_id)
        if job.state == "running" and job.attempt == attempt and job.worker == worker:
            self.hub.mark_lost(job_id, attempt, retry=True, why=f"{worker}: {why}")
            log.info("job %s attempt %s interrupted on %s; queued again", job_id, attempt, worker)
        self.timed_out.discard(job_id)
        self.cancel_sent.pop(job_id, None)
        self.offered.pop(job_id, None)
        self.offer_ids.pop(job_id, None)
        self._control(worker, "job.recorded", {"job_id": job_id, "attempt": attempt})

    def _files(self, document: dict) -> dict[str, Path]:
        """Where the hub holds each file a result names: in a storage location it reads."""
        out = {}
        for f in document.get("files", []):
            where = f.get("where") or {}
            if where.get("kind") == "hub":
                held = resolve(self.files_root, where.get("url", "")) if self.files_root else None
                if held is not None:
                    out[f["name"]] = held
                continue
            root = self.storages.get(where.get("storage"))
            if root is not None and where.get("path"):
                path = (root / where["path"]).resolve()
                if path.is_relative_to(root.resolve()):
                    out[f["name"]] = path
        return out

    # 2. Heartbeats

    def check_heartbeats(self) -> None:
        now = self.clock()
        if now - self.started < self.expiry_s:
            return  # after the hub starts, give every worker one expiry period first
        for job in self.hub.running_jobs():
            beat = self.bus.get_key(f"hb:{job.worker}")
            if beat is None:
                self._lose(job, f"{job.worker} stopped answering")
                self.hub.set_worker(job.worker, "offline")
            elif (
                beat != f"{job.id}:{job.attempt}"
                and now - self.offered.get(job.id, self.started) >= self.expiry_s
            ):
                self._lose(job, f"{job.worker} says it holds {beat}")

    def _lose(self, job: Job, why: str) -> None:
        retry = job.attempt <= self.retries
        self.hub.mark_lost(job.id, job.attempt, retry=retry, why=why)
        self.offered.pop(job.id, None)
        self.offer_ids.pop(job.id, None)
        self.cancel_sent.pop(job.id, None)
        log.warning(
            "job %s attempt %s lost (%s); %s",
            job.id,
            job.attempt,
            why,
            "queued again" if retry else "ended",
        )

    # 3. Cancels and time limits

    def check_cancels(self) -> None:
        now = self.clock()
        for job in self.hub.running_jobs():
            started = self.offered.get(job.id)
            if (
                started is not None
                and now - started > job.time_limit_s
                and job.id not in self.timed_out
            ):
                self.timed_out.add(job.id)
                job = self.hub.cancel_job(job.id, TIME_LIMIT, by="hub")
            if not job.cancel_requested:
                continue
            sent = self.cancel_sent.get(job.id)
            if sent is None:
                self._control(
                    job.worker,
                    "job.cancel",
                    {"job_id": job.id, "attempt": job.attempt, "reason": job.cancel_requested},
                )
                self.cancel_sent[job.id] = now
            elif now - sent > self.cancel_grace_s:
                self.hub.cancel_unanswered(job.id)
                self.hub.set_worker(job.worker, "offline")  # nothing new until it is ready
                self.cancel_sent.pop(job.id)

    # 4. Offers

    def assign(self) -> int:
        """Offer each job that can start; for one that cannot, record why (`job.waiting`)."""
        offered = 0
        workers = self.hub.workers()
        available = {
            w.name
            for w in workers
            if w.state == "idle" and self.bus.get_key(f"hb:{w.name}") == "idle"
        }
        taken: set[str] = set()
        for job in self.hub.ready_jobs():
            fits, reasons = self._qualify(job, workers)
            free = [f for f in fits if f[3].name in available]
            if free:
                best = min(free, key=lambda f: f[:3])
                if self._hold(job, best, fits, available, taken):
                    rank = min(f[0] for f in fits if f[3].state == "busy" or f[3].name in taken)
                    why = {
                        "why": "held",
                        "message": f"held up to {self.holds[job.pipeline]:g} s for a "
                        f"worker of rank {rank}",
                        "workers": {f[3].name: f"rank {f[0]}" for f in fits},
                    }
                    if why != job.waiting:
                        self.hub.set_waiting(job.id, why)
                    continue
                self.held_since.pop(job.id, None)
                if not self.offer(job, best[3].name, best[4]):
                    continue
                available.discard(best[3].name)
                taken.add(best[3].name)
                offered += 1
                continue
            for f in fits:
                w = f[3]
                reasons[w.name] = (
                    f"busy with job {w.job_id}"
                    if w.state == "busy"
                    else "busy"
                    if w.name in taken
                    else "offline"
                )
            why = self._why(job, fits, reasons)
            if why != job.waiting:
                self.hub.set_waiting(job.id, why)
        return offered

    def _hold(self, job: Job, best: tuple, fits: list, available: set, taken: set) -> bool:
        """Whether to keep an important job back for a better-ranked worker that is busy.

        A job at or above the hold priority, whose pipeline has a hold time, waits that
        long for a worker of the best rank among those alive, rather than go to a
        worse-ranked one now (ADR 0006). No running job is stopped to make room.
        """
        hold = self.holds.get(job.pipeline)
        if not hold or job.priority < self.hold_priority:
            return False
        alive = [
            f for f in fits if f[3].name in available or f[3].name in taken or f[3].state == "busy"
        ]
        if best[0] <= min(f[0] for f in alive):
            return False
        since = self.held_since.setdefault(job.id, self.clock())
        if self.clock() - since < hold:
            return True
        self.held_since.pop(job.id, None)
        return False

    @staticmethod
    def _why(job: Job, fits: list, reasons: dict[str, str]) -> dict:
        if any(not r.startswith("offline") for r in (reasons[f[3].name] for f in fits)):
            n = len(fits)
            message = (
                f"{n} worker{'s' if n > 1 else ''} that can take it {'are' if n > 1 else 'is'} busy"
            )
            return {"why": "busy", "message": message, "workers": reasons}
        if fits:
            return {
                "why": "offline",
                "message": "the workers that can take it are offline",
                "workers": reasons,
            }
        message = (
            f"no worker in the pool can take {job.pipeline}"
            if reasons
            else "the pool has no workers"
        )
        return {"why": "none_can", "message": message, "workers": reasons}

    def _qualify(self, job: Job, workers: list) -> tuple[list, dict[str, str]]:
        """The workers that could run the job, ignoring whether they are free, and why
        each other worker cannot."""
        dataset = None
        if job.dataset_id and reads_images(self.hub.find_pipeline(job.pipeline)):
            dataset = self.hub.dataset(job.dataset_id)
        fits, reasons = [], {}
        for worker in workers:
            ready = worker.ready
            if ready is None:
                reasons[worker.name] = "has not said what it can run"
                continue
            if job.pipeline not in ready.get("takes", []):
                reasons[worker.name] = (
                    ready.get("cannot", {}).get(job.pipeline) or f"does not take {job.pipeline}"
                )
                continue
            minimum = ready.get("min_priority")
            if minimum is not None and job.priority < minimum:
                reasons[worker.name] = f"takes priority {minimum} and above"
                continue
            location = None
            if dataset is not None:
                reads = ready.get("storage", {})
                location = next((loc for loc in dataset.locations if loc.storage in reads), None)
                if location is None:
                    stores = ", ".join(sorted({loc.storage for loc in dataset.locations}))
                    unread = ready.get("unread") or {}
                    why = next(
                        (unread[loc.storage] for loc in dataset.locations if loc.storage in unread),
                        None,
                    )
                    reasons[worker.name] = (
                        f"cannot read {stores} now: {why}" if why else f"does not read {stores}"
                    )
                    continue
            fits.append(
                (ready.get("rank", 5), worker.idle_since or "", worker.name, worker, location)
            )
        return fits, reasons

    def artefacts(self, job: Job) -> list[dict]:
        """The job's input files as its offer carries them (signalling section 5).

        Each names its job and role, or its project and name, with its sha256 and
        size; `fetch` is where the worker can ask the hub for it, and `storage` and
        `key` where it can read it itself, if it reads that storage location.
        """
        out = []
        for item in self.hub.resolved_inputs(job):
            where = item.pop("where", None) or {}
            item["fetch"] = f"jobs/{job.id}/inputs/{item['as']}"
            if where.get("kind") == "storage":
                item |= {"storage": where["storage"], "key": where["path"]}
            elif item["kind"] == "project_file" and PROJECTS in self.storages:
                item |= {"storage": PROJECTS, "key": f"{item['project_id']}/{item['name']}"}
            out.append(item)
        return out

    def offer(self, job: Job, worker: str, location) -> bool:
        """Record the job as the worker's, then put the offer on the worker's stream."""
        try:
            artefacts = self.artefacts(job)
        except HubError as error:
            log.error("job %s cannot be offered: %s", job.id, error)
            return False
        job = self.hub.start_job(job.id, worker)
        self.hub.set_worker(worker, "busy", job_id=job.id)
        dataset = None
        if location is not None:
            d = self.hub.dataset(job.dataset_id)
            dataset = {
                "dataset_id": d.id,
                "storage": location.storage,
                "key": location.key,
                "first": d.first,
                "last": d.last,
            }
        self.offered[job.id] = self.clock()
        self.offer_ids.pop(job.id, None)
        self.offer_ids[job.id] = self.bus.add(
            f"jobs:{worker}",
            "job.offer",
            {
                "job_id": job.id,
                "attempt": job.attempt,
                "dataset_id": job.dataset_id,  # also when its images are not read
                "question": job.question,
                "pipeline": job.pipeline,
                "settings": job.settings,
                "requester": job.requester,
                "inputs": {"dataset": dataset, "artefacts": artefacts},
                "time_limit_s": job.time_limit_s,
                "priority": job.priority,
                "supersedes": job.supersedes,
            },
            sender=SENDER,
        )
        return True

    def _control(self, worker: str, type_: str, body: dict) -> None:
        self.bus.add(f"control:{worker}", type_, body, sender=SENDER)
