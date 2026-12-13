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

Not yet here: hold times for high-priority jobs, minimum program versions, a
worker's paused pipelines, `job.waiting` events, and resending events after a
crash between the store and the stream (section 14, item 2).
"""

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from rapd3.bus import Bus, Message
from rapd3.hub.files import resolve
from rapd3.hub.hub import ANSWERS, Hub, HubError, StaleReport
from rapd3.hub.models import Job

log = logging.getLogger(__name__)

GROUP = "hub"
SENDER = "hub"
TIME_LIMIT = "time limit"


class Dispatcher:
    def __init__(
        self,
        hub: Hub,
        bus: Bus,
        *,
        storages: dict[str, Path],
        files_root: Path | None = None,
        expiry_s: float = 15.0,
        cancel_grace_s: float = 30.0,
        retries: int = 1,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.hub, self.bus = hub, bus
        self.storages = {name: Path(root) for name, root in storages.items()}
        self.files_root = Path(files_root) if files_root else None
        self.expiry_s, self.cancel_grace_s, self.retries = expiry_s, cancel_grace_s, retries
        self.clock = clock
        self.started = clock()
        self.offered: dict[str, float] = {}  # job id: when its offer went out
        self.cancel_sent: dict[str, float] = {}
        self.timed_out: set[str] = set()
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
        handled = self.read_reports(block_s=block_s)
        self.check_heartbeats()
        self.check_cancels()
        self.assign()
        return handled

    # 1. Reports

    def read_reports(self, *, block_s: float = 0) -> int:
        streams = [f"worker-events:{w.name}" for w in self.hub.workers()]
        if not streams:
            time.sleep(block_s)
            return 0
        messages = self.bus.read(GROUP, GROUP, streams, block_s=block_s)
        for message in messages:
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
        return len(messages)

    def handle(self, worker: str, message: Message) -> None:
        """Act on one report. Safe to repeat: a report may be delivered again."""
        body = message.body
        match message.type:
            case "worker.ready":
                self._ready(worker, body)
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

    def _ready(self, worker: str, body: dict) -> None:
        for gone in body.get("abandoned", []):
            job = self.hub.job(gone["job_id"])
            if job.state == "running" and job.worker == worker and job.attempt == gone["attempt"]:
                self._lose(job, f"{worker} restarted while running it")
        held = self.hub.worker(worker).job_id
        if held:
            job = self.hub.job(held)
            if job.state == "running" and job.worker == worker:
                self._lose(job, f"{worker} said it was ready while holding it")
        self.hub.set_worker(worker, "idle", ready=body)

    def _finished(self, worker: str, body: dict) -> None:
        job_id, attempt, outcome = body["job_id"], body["attempt"], body["outcome"]
        step, reason = body.get("step"), body.get("reason")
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
        self._control(worker, "job.recorded", {"job_id": job.id, "attempt": job.attempt})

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
        offered = 0
        idle = [
            w
            for w in self.hub.workers()
            if w.state == "idle" and self.bus.get_key(f"hb:{w.name}") == "idle"
        ]
        for job in self.hub.ready_jobs():
            choice = self._choose(job, idle)
            if choice is None:
                continue
            worker, location = choice
            self.offer(job, worker.name, location)
            idle.remove(worker)
            offered += 1
        return offered

    def _choose(self, job: Job, idle: list) -> tuple | None:
        dataset = self.hub.dataset(job.dataset_id) if job.dataset_id else None
        fits = []
        for worker in idle:
            ready = worker.ready or {}
            if job.pipeline not in ready.get("takes", []):
                continue
            minimum = ready.get("min_priority")
            if minimum is not None and job.priority < minimum:
                continue
            location = None
            if dataset is not None:
                reads = ready.get("storage", {})
                location = next((loc for loc in dataset.locations if loc.storage in reads), None)
                if location is None:
                    continue
            fits.append(
                (ready.get("rank", 5), worker.idle_since or "", worker.name, worker, location)
            )
        if not fits:
            return None
        best = min(fits, key=lambda f: f[:3])
        return best[3], best[4]

    def offer(self, job: Job, worker: str, location) -> None:
        """Record the job as the worker's, then put the offer on the worker's stream."""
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
        self.bus.add(
            f"jobs:{worker}",
            "job.offer",
            {
                "job_id": job.id,
                "attempt": job.attempt,
                "question": job.question,
                "pipeline": job.pipeline,
                "settings": job.settings,
                "requester": job.requester,
                "inputs": {"dataset": dataset, "artefacts": []},
                "time_limit_s": job.time_limit_s,
                "priority": job.priority,
            },
            sender=SENDER,
        )

    def _control(self, worker: str, type_: str, body: dict) -> None:
        self.bus.add(f"control:{worker}", type_, body, sender=SENDER)
