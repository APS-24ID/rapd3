# Redis carries the messages between rapd3's own processes

*Decided by the maintainer on 2026-11-30. Supersedes ADR 0002. Amended 2026-12-01: the hub assigns each job to an idle worker through that worker's own stream, instead of workers pulling from a stream per kind and label (see `docs/research/rapd3-redis-signalling.md`, section 6). Amended 2026-12-02: workers take named pipelines and are chosen by rank, with no kinds or labels, and get their Redis users from the hub (ADR 0006). Amended 2026-12-06: each worker reports on its own stream, and acknowledges a job only once the hub confirms it has recorded the result (ADR 0014). Amended 2026-12-14: at NE-CAT, rapd3 runs a Redis server of its own on the hub's machine, not the controls team's (phase 1 plan, decision 39). Amended 2026-12-20: at NE-CAT, rapd3 uses NE-CAT's shared Redis, a master and two replicas behind Sentinel, and workers' Redis users are made by an administrator on every server, not by the hub (decision 39, amended).*

_Amended 2026-12-20 to 24. The hub's store is MongoDB (ADR 0015), so a single machine needs a MongoDB server but still no Redis; the local message layer stays on SQLite. Record changes from another system come over HTTP through a connector, not on a `records` stream (ADR 0021). Signals and dataset summaries that a replaced master dropped are sent again by the sender and the outlet; `WAIT` is not used (signalling note, section 14, item 8)._

rapd3's own processes pass messages to each other through Redis (or Valkey, which accepts the same commands). These processes are the hub, the workers, the senders, the record adapter and the publisher. Redis carries:

- the signal that data are ready;
- jobs from the hub to workers;
- each worker's claim, heartbeat, progress events, result summary and cancellation;
- the hub's event stream.

## Why

The maintainer's reasons: NE-CAT already runs Redis, and rapd3 should have one way of passing messages everywhere, not one for workers and another for site systems. Running on a single laptop must not need Redis.

## The decision

Anything that must not be lost travels on a Redis stream read through a consumer group. An entry stays pending until the reader acknowledges it, so a message cannot simply disappear the way a popped list entry does. Liveness uses keys that expire.

The hub's working store stays the record of every job's condition. Redis delivers messages; it does not hold the truth about a job. The hub stays the only program that writes the working store and the shared record.

## One machine without Redis

On a single machine, such as a laptop, no Redis is needed. The core defines the message operations once (add to a stream, read through a group, acknowledge, list pending, claim stale entries, expiring keys) and has two back ends: Redis, and a local one that keeps the same streams in a SQLite file beside the hub's store, which only processes on that machine open. `rapd3` uses the local one unless a Redis address is set. A second machine joining the pool needs Redis. Every process uses the same streams and the same rules on either back end, so a pipeline, the worker and the hub cannot tell which is in use, and tests run against both.

## People

People do not talk to Redis. The web page, the command line's person-facing commands and AI agents still reach the hub over HTTP and sign in, because Redis cannot check a person's sign-in or limit what they see to their groups. The web page's live view stays Server-Sent Events. The hub serves them by following its own event stream.

## How each message travels

| Message | Redis structure |
|---|---|
| Data ready (from a sender) | Stream `signals`, consumer group `hub` |
| Record changes from a site's adapter | Stream `records`, consumer group `hub` |
| A worker ready for work | `worker.ready` on the worker's own `worker-events:<worker>`, with the pipelines the worker takes, what it has, the storage locations it reads, its rank and its minimum priority, sent when it starts, after each job and when its programs change |
| A job assigned to a worker | Stream `jobs:<worker>`, read by that worker alone. The hub picks the most important job the idle worker can run and adds it there, so priority, the standard-first rule, waiting for another job, limits such as ADR 0005's and matching by pipeline, programs, storage and rank (ADR 0006) all stay in the hub. *Before 2026-12-01:* one stream for each kind and label, such as `jobs:reduce:gpu`, pulled by idle workers, with a second stream for urgent work. |
| Claim, progress, result summary, failure | Stream `worker-events:<worker>`, one per worker, consumer group `hub`. A worker acknowledges its job entry only after the hub answers its `job.finished` with `job.recorded` on `control:<worker>` (ADR 0014). *Before 2026-12-06:* one shared `worker-events` stream, and the entry acknowledged straight after the last message. |
| Heartbeat | Key `hb:<worker>` with a short expiry, renewed every few seconds |
| Cancel | Stream `control:<worker>`, read by that worker alone |
| Events for consumers | Stream `events`, written by the hub only and trimmed by length. The full ordered log stays in the working store. |

All keys share a prefix for each installation (for example `rapd3:<site>:`), so one Redis server can serve several hubs, or sit next to other systems without clashing.

Result files are not sent through Redis. Messages are small JSON documents. Files are uploaded to the hub over HTTP, as before, or left on shared storage and referenced by path and checksum.

## What the hub does with it

- It records a claim, an outcome or progress in the working store before it acknowledges the message.
- A job is marked *lost* when its worker's heartbeat key has expired and its entry has been pending longer than the lease. The job is then queued once more or failed, according to the pipeline's rule. `XAUTOCLAIM` and `XPENDING` give the hub what it needs to find such jobs. _Amended 2026-12-06 (ADR 0014): the hub finds lost jobs by comparing heartbeats with its own records._
- After a restart the hub reads its consumer groups from their last acknowledged position. Running workers keep working and their messages wait in Redis. Before marking any job lost it waits one lease period.

## Security

Each kind of process gets its own Redis user, defined with ACLs and limited to its keys:

- a worker reads its own job stream and its control stream, and writes its own `worker-events:<worker>` and its heartbeat key, and no other worker's;
- a sender writes only `signals`;
- the publisher reads only `events`.

The hub creates and removes workers' Redis users itself (`rapd3 pool add-worker` and `remove-worker`, with a one-time join token: ADR 0006), so its own Redis user may manage ACL users and no other user may. *Amended 2026-12-20:* `ACL SETUSER` is not replicated, so on a master with replicas a user made by the hub on the master alone would be unknown after a failover. An administrator makes workers' users instead, on every server, from the exact commands `rapd3 pool add-worker` prints (the password given by its sha256), and deletes them from those `remove-worker` prints; the hub's user may only read users, to check that every server knows each worker's, and warns when one does not. Redis traffic between hosts uses TLS. A worker therefore holds Redis credentials for its own user, but no database credentials and no site file.

## Considered options

- **HTTP between workers and the hub, no Redis in the core (ADR 0002).** Superseded, for the reasons above. It also had the HTTP claim for workers and Redis only at NE-CAT's edges, which is two ways of passing messages. Further points in favour of Redis: RAPD 2's beamline feeds are already Redis streams, so the sender passes messages from one Redis to another in the same form, and workers are handed jobs at once instead of polling.
- **Redis lists as in RAPD 2.** Rejected. A popped entry leaves no trace that it was taken, which is how 4 to 7% of RAPD 2's integrations could start and never finish with nothing recording it. Streams with consumer groups, plus the hub's job record, close that gap.
- **Redis pub/sub for events.** Rejected inside rapd3. A listener misses whatever is sent while it is away. A site can still publish on pub/sub channels through its own publisher where old listeners need it.
- **Redis on every installation, a laptop included.** Rejected: a single machine must work after `pip install` alone. Hence the local back end.
- **Redis as the job record itself (RQ, Celery).** Rejected. The job record stays in the hub's store next to the results it produces, where people search and are shown it.

## Consequences

- A single machine still works after `pip install rapd3` and one command, with no Redis (ease-of-use target 1, R 5.1, holds). A pool of more than one machine needs a Redis or Valkey server beside the hub.
- The core carries a message layer with two back ends, and both must pass the same tests, including the kill tests below. The local back end is a small amount of code on SQLite, which the hub already uses.
- The core depends on the `redis` Python client (MIT).
- A worker reaches Redis, and reaches the hub over HTTP only to upload files. A machine behind a firewall needs both, or a TLS-terminating proxy.
- The hub needs no long-polling claim endpoint and workers need no polling: a worker waits on its own stream with a blocked `XREADGROUP` and receives a job as soon as the hub assigns it.
- Systems that can read a stream follow `events` with their own read-only user and consumer group. A publisher in a site package that reshapes events is kept only for a system that cannot read a stream; phase 1 has none, and rapd3 does not write RAPD 2's pub/sub channels (*amended 2026-12-05 by ADR 0013*, which replaced a publisher reshaping events for remote and the collection software).
- At NE-CAT rapd3 should use its own Redis server, or at least its own key prefix and users, so that RAPD 2's queues and the beamline's streams are untouched while the two run side by side. _Settled 2026-12-20: its own prefix and users on NE-CAT's shared Redis, in use since 2026-12-24._
- Redis's licence, which changed in 2024, now matters to every installation. Valkey (BSD) can stand in, and the core uses only streams, consumer groups, expiring keys and ACLs, which both support.
- The lease logic still needs the kill tests of the design note (section 6.4): kill the worker, cut the network, restart the hub, restart Redis, cancel mid-job. Restarting Redis without persistence loses stream entries, so Redis must run with append-only persistence, or the hub must re-add every queued job it holds after Redis restarts. The hub does the second in either case.
