"""A worker: one job at a time, given to it by the hub (signalling note, sections 6 to 9).

It says what it takes and reads with `worker.ready`, waits on its own
`jobs:<worker>` stream, and runs each job as a child process (`rapd3 run`) in
its own process group, so a pipeline that crashes cannot take the worker with
it and a cancel stops every program the job started. While a job runs it sends
each step from the job's `progress.jsonl`, renews `hb:<worker>` with the job it
holds, and listens on `control:<worker>` for a cancel.

At the end it sends `job.finished` and waits for the hub's `job.recorded`,
sending again every 30 s, before acknowledging the offer: a job counts as done
only once the hub holds its result (ADR 0014).

The job's folder is `<results>/<dataset id>/<job id>.<attempt>`, in the storage
location `results`, which the hub reads. A worker that cannot write there
(`upload_to`) sends each file to the hub over HTTP before reporting, and the
result names them as held by the hub.

It names to the hub only the storage it can read just then, and looks again every
`storage_s`, so it is given no job whose images are not mounted yet.
"""

import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from rapd3.bus import Bus, Message
from rapd3.hub.client import HubClient
from rapd3.hub.files import PROJECTS
from rapd3.machine import first_host, here
from rapd3.runner.pipeline import find_pipeline, installed
from rapd3.runner.programs import program_env
from rapd3.worker.probe import capabilities
from rapd3.worker.storage import Storage

log = logging.getLogger(__name__)

RESULTS = "results"
# A job the worker stops because it is stopping itself: not the job's failure, so the
# hub queues it again rather than ending it (the hub's INTERRUPTED).
INTERRUPTED = "interrupted"
STOPPING = "the worker is stopping"


class Worker:
    def __init__(
        self,
        name: str,
        bus: Bus,
        *,
        results_root: Path,
        takes: list[str] | None = None,
        storage: dict[str, str] | None = None,
        threads: int = 0,
        gpu: bool = False,
        rank: int = 5,
        min_priority: int | None = None,
        heartbeat_s: float = 5.0,
        expiry_s: float = 15.0,
        resend_s: float = 30.0,
        stop_grace_s: float = 10.0,
        command: list[str] | None = None,
        available: Callable[[], list[str]] = installed,
        upload_to: HubClient | None = None,
        fetch_from: HubClient | None = None,
        find: Callable[[str], type] = find_pipeline,
        reprobe_s: float = 3600.0,
        storage_s: float = 10.0,
    ):
        self.name, self.bus = name, bus
        self.results_root = Path(results_root).resolve()
        self.takes = takes
        self.storage = storage if storage is not None else {"local": "/"}
        # rapd3's own folder of project files may be empty; only images are looked for.
        self.images = Storage({k: v for k, v in self.storage.items() if k != PROJECTS})
        self.storage_s, self.looked_at = storage_s, 0.0
        self.threads, self.gpu, self.rank, self.min_priority = threads, gpu, rank, min_priority
        self.heartbeat_s, self.expiry_s = heartbeat_s, expiry_s
        self.resend_s, self.stop_grace_s = resend_s, stop_grace_s
        self.command = command or [sys.executable, "-m", "rapd3"]
        self.available = available
        self.find, self.reprobe_s = find, reprobe_s
        self.found: tuple[list[str], dict, dict] | None = None  # takes, cannot, programs
        self.probed_at = 0.0
        self.upload_to = upload_to  # files go to the hub, not the results location
        self.fetch_from = fetch_from or upload_to  # inputs it cannot read come from the hub
        self.holding: str | None = None
        self.child: subprocess.Popen | None = None  # the job's process, while it runs
        self.beat_lock = threading.RLock()
        self.jobs, self.control = f"jobs:{name}", f"control:{name}"

    # What it says about itself

    def probe(self) -> bool:
        """Find what this machine can run, now; whether it changed since the last probe."""
        here = self.available()
        names = here if self.takes is None else self.takes
        takes, cannot, programs = capabilities(
            [n for n in names if n in here],
            gpu=self.gpu,
            find=self.find,
            named=self.takes is not None,
        )
        for name in names:
            if name not in here:
                cannot[name] = "not installed"
        changed = self.found is not None and (
            self.found[:2] != (takes, cannot)
            or {k: v["version"] for k, v in self.found[2].items()}
            != {k: v["version"] for k, v in programs.items()}
        )
        self.found, self.probed_at = (takes, cannot, programs), time.monotonic()
        for name, reason in cannot.items():
            log.warning("cannot take %s: %s", name, reason)
        return changed

    def look(self) -> bool:
        """Find which storage can be read, now; whether that changed since the last look."""
        before = self.images.unread
        changed = self.images.look()
        self.looked_at = time.monotonic()
        for name, why in self.images.unread.items():
            if name not in before:
                log.warning("cannot read %s: %s", name, why)
        for name in before:
            if name not in self.images.unread:
                log.info("can read %s again", name)
        return changed

    def pipelines(self) -> list[str]:
        """The pipelines it takes and can run, as last probed."""
        if self.found is None:
            self.probe()
        here = self.available()
        return [p for p in self.found[0] if p in here]

    def ready_body(self, abandoned: list[dict] | None = None) -> dict:
        if self.found is None:
            self.probe()
        _takes, cannot, programs = self.found
        return {
            "takes": self.pipelines(),
            "cannot": cannot,
            **here(first_host(self.bus)),
            "has": {"cores": os.cpu_count(), "gpu": self.gpu, "programs": programs},
            "storage": {k: v for k, v in self.storage.items() if k not in self.images.unread},
            "unread": self.images.unread,
            "rank": self.rank,
            "min_priority": self.min_priority,
            "abandoned": abandoned or [],
        }

    def _send(self, type_: str, body: dict) -> None:
        self.bus.add(f"worker-events:{self.name}", type_, body, sender=f"worker:{self.name}")

    # The loop

    def serve(self, stop: threading.Event, *, again_s: float = 5.0) -> None:
        """Serve until `stop`. A failure, such as the message layer gone for longer
        than its retries, is logged and the worker starts again, as after a restart:
        the job it was running is stopped and let go of, and the hub is told it was
        abandoned (`_abandon`), so the worker is free for the next one."""
        beating = threading.Thread(target=self._beat, args=(stop,), daemon=True)
        beating.start()
        while not stop.is_set():
            try:
                self._serve(stop)
            except Exception:
                log.exception("worker %s failed; starting again in %.0f s", self.name, again_s)
                self._let_go()
                stop.wait(again_s)

    def _let_go(self) -> None:
        """After a failure: stop the job's process if it still runs, and hold nothing.
        The heartbeat is not written here, since the message layer may be what failed:
        the next beat says `idle`."""
        child, self.child = self.child, None
        if child is not None and child.poll() is None:
            log.warning("stopping the job %s was running", self.name)
            self._stop(child)
        with self.beat_lock:
            self.holding = None

    def _serve(self, stop: threading.Event) -> None:
        self._beat_once()
        self.probe()
        self.look()
        self._send("worker.ready", self.ready_body(self._abandon()))
        log.info("worker %s ready for %s", self.name, ", ".join(self.pipelines()) or "nothing")
        while not stop.is_set():
            for message in self.bus.read(
                self.name, self.name, [self.jobs, self.control], block_s=0.5, count=1
            ):
                if message.stream == self.jobs:
                    self.run_offer(message, stop)
                    self._send("worker.ready", self.ready_body())
                else:  # a cancel or confirmation for a job no longer here
                    self.bus.ack(self.name, self.control, message.entry_id)
            if time.monotonic() - self.probed_at >= self.reprobe_s and self.probe():
                log.info("its programs changed; telling the hub")
                self._send("worker.ready", self.ready_body())
            if time.monotonic() - self.looked_at >= self.storage_s and self.look():
                log.info("the storage it can read changed; telling the hub")
                self._send("worker.ready", self.ready_body())
        self._send("worker.stopping", {"giving_up": False})
        self.bus.delete_key(f"hb:{self.name}")

    def _abandon(self) -> list[dict]:
        """Offers left from before a restart are not run: the hub is told they are lost."""
        gone = []
        for message in self.bus.pending(self.name, self.jobs):
            gone.append({"job_id": message.body["job_id"], "attempt": message.body["attempt"]})
            self.bus.ack(self.name, self.jobs, message.entry_id)
        return gone

    def _beat_once(self) -> None:
        # Read and written under one lock: a beat that read "idle" just before a job
        # was taken must not land after the job's own, or the hub judges it lost.
        with self.beat_lock:
            self.bus.set_key(f"hb:{self.name}", self.holding or "idle", self.expiry_s)

    def _hold(self, holding: str | None) -> None:
        """Take or let go of a job, and say so in the heartbeat at once."""
        with self.beat_lock:
            self.holding = holding
            self._beat_once()

    def _beat(self, stop: threading.Event) -> None:
        while not stop.wait(self.heartbeat_s):
            try:
                self._beat_once()
            except Exception:
                log.exception("heartbeat failed")

    # One job

    def run_offer(self, message: Message, stop: threading.Event) -> None:
        offer = message.body
        job_id, attempt = offer["job_id"], offer["attempt"]
        ids = {"job_id": job_id, "attempt": attempt}
        dataset = (offer.get("inputs") or {}).get("dataset")
        reason = None
        if offer["pipeline"] not in self.pipelines() or (
            dataset and dataset["storage"] not in self.storage
        ):
            reason = "cannot run it here"
        elif dataset:
            self.look()
            reason = self.images.unread.get(dataset["storage"])
        if reason:
            self._send("job.refused", ids | {"reason": reason})
            self.bus.ack(self.name, self.jobs, message.entry_id)
            return
        self._hold(f"{job_id}:{attempt}")
        self._send("job.claimed", ids)
        dataset_id = offer.get("dataset_id") or (dataset or {}).get("dataset_id")
        folder = self.results_root / (dataset_id or "none")
        workdir = folder / f"{job_id}.{attempt}"
        finished = self._run(offer, workdir, ids, stop)
        self._report(finished, ids, stop)
        self.bus.ack(self.name, self.jobs, message.entry_id)
        self._hold(None)

    def _inputs(self, artefacts: list[dict], folder: Path) -> list[dict]:
        """Each input file where this worker can read it: from a storage location it
        reads, or else fetched from the hub. `rapd3 run` checks each against its sha256."""
        out = []
        for a in artefacts:
            path = None
            storage, key = a.get("storage"), a.get("key")
            if storage == RESULTS:
                path = Path(self.results_root) / key
            elif storage in self.storage:
                path = Path(self.storage[storage]) / key
            if (path is None or not path.is_file()) and self.fetch_from and a.get("fetch"):
                try:
                    path = self.fetch_from.fetch(a["fetch"], folder / a["as"] / a["name"])
                except Exception as error:  # the run then fails, naming the input
                    log.warning("could not fetch %s: %s", a["fetch"], error)
            item = {k: v for k, v in a.items() if k not in ("fetch", "storage", "key", "size")}
            out.append(item | {"path": str(path or folder / a["as"] / a["name"])})
        return out

    def _run(self, offer: dict, workdir: Path, ids: dict, stop: threading.Event) -> dict:
        dataset = (offer.get("inputs") or {}).get("dataset")
        job = {
            "job_id": ids["job_id"],
            "attempt": ids["attempt"],
            "requester": offer["requester"],
            "settings": offer.get("settings") or {},
        }
        artefacts = (offer.get("inputs") or {}).get("artefacts") or []
        if offer.get("supersedes"):
            job["supersedes"] = offer["supersedes"]
        if artefacts:
            job["inputs"] = self._inputs(artefacts, workdir.parent / f"{workdir.name}.inputs")
        if dataset:
            master = Path(self.storage[dataset["storage"]]) / dataset["key"]
            job["dataset"] = {
                "dataset_id": dataset["dataset_id"],
                "master": str(master),
                "first": dataset.get("first"),
                "last": dataset.get("last"),
            }
        workdir.parent.mkdir(parents=True, exist_ok=True)
        job_file = workdir.parent / f"{workdir.name}.job.json"
        job_file.write_text(json.dumps(job, indent=2) + "\n")
        command = [
            *self.command,
            "run",
            offer["pipeline"],
            "--job",
            str(job_file),
            "--workdir",
            str(workdir),
            "--worker",
            self.name,
            "-j",
            str(self.threads),
        ]
        if offer.get("time_limit_s"):  # the hub ends the job then; no program outlives it
            command += ["--timeout", str(offer["time_limit_s"])]
        if self.upload_to:
            command.append("--on-hub")
        else:
            command += ["--storage", f"{RESULTS}={self.results_root}"]
        if self.gpu:
            command.append("--gpu")
        with open(workdir.parent / f"{workdir.name}.out", "w") as out:
            child = subprocess.Popen(
                command,
                # Not the worker's own: that may be a terminal that has since closed,
                # and no Python starts with it.
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=program_env(),
            )
        self.child = child
        sent, cancelled, interrupted = 0, None, False
        while child.poll() is None:
            sent = self._progress(workdir, ids, sent)
            for message in self.bus.read(self.name, self.name, [self.control], block_s=0.2):
                if message.type == "job.cancel" and _names(message.body, ids):
                    cancelled = message.body.get("reason") or "cancelled"
                self.bus.ack(self.name, self.control, message.entry_id)
            if cancelled or stop.is_set():
                interrupted = not cancelled
                self._stop(child)
        self.child = None
        self._progress(workdir, ids, sent)
        last_step = self._last_step(workdir)
        if cancelled:
            return ids | {"outcome": "cancelled", "step": last_step, "reason": cancelled}
        if interrupted:
            # Nothing wrong with the job: the hub queues it again, for this or another worker.
            return ids | {"outcome": INTERRUPTED, "step": last_step, "reason": STOPPING}
        result, failure = workdir / "result.json", workdir / "failure.json"
        if result.exists():
            document = json.loads(result.read_text())
            if self.upload_to:
                problem = self._upload(document, workdir)
                if problem:
                    return ids | {"outcome": "failed", "step": "upload", "reason": problem}
            return ids | {
                "outcome": document["provenance"]["execution"]["outcome"],
                "document": document,
            }
        if failure.exists():
            failed = json.loads(failure.read_text())
            return ids | {"outcome": "failed", "step": failed["step"], "reason": failed["reason"]}
        return ids | {
            "outcome": "failed",
            "step": last_step or "worker",
            "reason": f"rapd3 run ended with status {child.returncode} and wrote "
            f"no outcome; see {workdir.name}.out",
        }

    def _upload(self, document: dict, workdir: Path) -> str | None:
        """Send each file the result names to the hub; what went wrong, if anything."""
        for ref in document["files"]:
            if ref["where"]["kind"] != "hub":
                continue
            path = workdir / ref["name"]
            if not path.is_file():
                path = next(workdir.rglob(ref["name"]), path)
            try:
                got = self.upload_to.upload(ref["where"]["url"], path)
            except Exception as error:
                return f"{ref['name']} could not be sent to the hub: {error}"
            if got.get("sha256") != ref["sha256"]:
                return f"{ref['name']} arrived at the hub changed"
        return None

    def _stop(self, child: subprocess.Popen) -> None:
        """End the job's whole process group, so no program it started is left running."""
        for sig, wait in ((signal.SIGTERM, self.stop_grace_s), (signal.SIGKILL, 5)):
            try:
                os.killpg(child.pid, sig)
            except ProcessLookupError:
                return
            try:
                child.wait(wait)
                return
            except subprocess.TimeoutExpired:
                continue

    def _progress(self, workdir: Path, ids: dict, sent: int) -> int:
        path = workdir / "progress.jsonl"
        if not path.exists():
            return sent
        lines = path.read_text().splitlines()
        complete = lines if path.read_text().endswith("\n") else lines[:-1]
        for line in complete[sent:]:
            step = json.loads(line)
            self._send(
                "job.progress",
                ids
                | {
                    "step": step["after"],
                    "status": "finished",
                    "summary_partial": step["summary_partial"],
                },
            )
        return max(sent, len(complete))

    def _last_step(self, workdir: Path) -> str | None:
        path = workdir / "progress.jsonl"
        if not path.exists():
            return None
        lines = path.read_text().splitlines()
        return json.loads(lines[-1])["after"] if lines else None

    def _report(self, finished: dict, ids: dict, stop: threading.Event) -> None:
        """Send `job.finished` until the hub says it has recorded it, or that the job
        is no longer this worker's (it was judged lost and given out again)."""
        while True:
            self._send("job.finished", finished)
            deadline = time.monotonic() + self.resend_s
            while time.monotonic() < deadline:
                for message in self.bus.read(self.name, self.name, [self.control], block_s=0.5):
                    self.bus.ack(self.name, self.control, message.entry_id)
                    if message.type == "job.recorded" and message.body == ids:
                        return
                    body = message.body
                    if message.type == "job.cancel" and _names(body, ids):
                        log.warning(
                            "the hub will not record %s (%s); giving it up", ids, body.get("reason")
                        )
                        return
                if stop.is_set() and time.monotonic() > deadline - self.resend_s + 5:
                    log.warning("stopping without the hub's word on %s", ids)
                    return


def _names(body: dict, ids: dict) -> bool:
    """Whether a message is about this attempt of the job. A cancel names the attempt:
    one left over for an earlier attempt, as the hub sends for each repeated report
    of an attempt judged lost, must not stop the next one."""
    return body.get("job_id") == ids["job_id"] and body.get("attempt") == ids["attempt"]
