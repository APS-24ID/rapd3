# Workers report on their own streams, finish on confirmation, and hold credentials for one job

*Decided by the maintainer on 2026-12-06, after a review of the phase 1 plan. Amends ADR 0003 and sections 2, 7, 8 and 15 of `docs/research/rapd3-redis-signalling.md`; recorded as decision 28 in section 8.1 of `docs/research/rapd3-phase1-plan.md`.*

Three rules govern what a worker can say and reach.

- **Each worker reports on its own stream.** A worker writes its reports (`worker.ready`, `worker.stopping` and every `job.*` message) to `worker-events:<worker>`. Its Redis user may append to that stream and no other, just as it may read only its own `jobs:<worker>` and `control:<worker>` and write only its own `hb:<worker>`. The hub reads every report stream in one blocking `XREADGROUP`, adding a stream when a worker is added and dropping it when the worker is removed. Which worker sent a report is the stream it arrived on. The envelope's `from` stays, for logs and display only.
- **A job is finished only once the hub confirms it.** After uploading its files the worker sends `job.finished` and waits. The hub validates the result, records it, and sends `job.recorded {job_id, attempt}` on `control:<worker>`. Only then does the worker acknowledge the offer on `jobs:<worker>` and send `worker.ready`. Until confirmed, it sends `job.finished` again every 30 seconds and on reconnecting; the hub treats a repeat with the same job id and attempt as the same report. Separately, the heartbeat `hb:<worker>` names the job the worker holds, or `idle`, and the hub compares it with its own records on every check: a job the hub holds as running on a worker whose heartbeat names another job, or none, is lost.
- **A worker's HTTP credential is good for the job it holds and nothing else.** It may fetch the inputs named in that job's offer, by job and role (`GET /jobs/<id>/inputs/<role>`), and upload files for that job, only while the hub records the job as offered to or held by that worker. It cannot list, read records, fetch another job's files or use the signed-in interface. A job's upload address closes when the job is finished or lost.

## Why

The review of 2026-12-06 found three ways a worker could break the record:

- **A finish could be lost silently.** Under the earlier order (send `job.finished`, then acknowledge), a Redis restart that lost `job.finished` after the acknowledgement left a job running for ever: its offer was acknowledged and its worker's heartbeat said `idle`, so the lost-job rule never fired. That is RAPD 2's failure. Confirmation closes the gap, and comparing heartbeats with the hub's records catches the same fault from any other cause.
- **A report's sender could be forged.** With one shared `worker-events` stream, the hub's check that a report came from "the worker its claim names" could only read `from`, which any worker can set. One compromised worker could then enter fabricated results, which the ledger (ADR 0007) would make permanent. A stream per worker is held to its owner by Redis itself.
- **A credential could reach every group's data.** Workers fetch reference models, which are groups' unpublished structures, and decision 27 invites workers on machines outside NE-CAT's network. A credential scoped to one job limits a compromised worker to the job it was given.

## Considered Options

- **One shared report stream, checked by `from`.** The design of 2026-12-01. Rejected: the check it relies on cannot be made.
- **Signed messages.** Would prove the sender, but need key management on every worker. The access rules already give the same proof.
- **Acknowledging before reporting**, with the hub inferring the finish. Rejected: a lost report then looks like success.

## Consequences

- The hub's read of report streams grows with the pool; at tens of workers one `XREADGROUP` over all of them is still a single call.
- A worker holds a finished job until confirmed. If the hub is down, the worker waits, and its heartbeat keeps the job from being judged lost; the job is not re-run.
- The local back end implements the same streams and the confirmation, and the kill tests cover both: Redis restarting between `job.finished` and `job.recorded`, and a worker restarting while waiting.
- Built in M3 with the Redis back end, as part of "the chain, across two machines".
