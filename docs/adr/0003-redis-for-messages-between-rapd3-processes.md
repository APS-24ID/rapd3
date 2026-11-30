# Redis carries the messages between RAPD 3's own processes

*Decided by the maintainer on 2026-11-30. Supersedes ADR 0002.*

RAPD 3's own processes pass messages to each other through Redis (or Valkey, which accepts the same commands). These processes are the hub, the workers, the senders, the record adapter and the publisher. Redis carries:

- the signal that data are ready;
- jobs from the hub to workers;
- each worker's claim, heartbeat, progress events, result summary and cancellation;
- the hub's event stream.

Anything that must not be lost travels on a Redis stream read through a consumer group. An entry stays pending until the reader acknowledges it, so a message cannot simply disappear the way a popped list entry does. Liveness uses keys that expire.

The hub's working store stays the record of every job's condition. Redis delivers messages; it does not hold the truth about a job. The hub stays the only program that writes the working store and the shared record.

People do not talk to Redis. The web page, the command line's person-facing commands and AI agents still reach the hub over HTTP and sign in, because Redis cannot check a person's sign-in or limit what they see to their groups. The web page's live view stays Server-Sent Events. The hub serves them by following its own event stream.

## How each message travels

| Message | Redis structure |
|---|---|
| Data ready (from a sender) | Stream `signals`, consumer group `hub` |
| Record changes from a site's adapter | Stream `records`, consumer group `hub` |
| A job ready to run | One stream for each kind and machine label, such as `jobs:reduce` or `jobs:reduce:gpu`, consumer group `workers`. A worker reads one entry only when it is idle. The hub adds a job only once nothing holds it back, so waiting for another job and the standard-first rule stay in the hub. Urgent work goes on a second stream for each kind, which workers read first. |
| Claim, progress, result summary, failure | Stream `worker-events`, consumer group `hub`. A worker acknowledges its job entry only after it has sent the job's last message. |
| Heartbeat | Key `hb:<worker>` with a short expiry, renewed every few seconds |
| Cancel | Stream `control:<worker>`, read by that worker alone |
| Events for consumers | Stream `events`, written by the hub only and trimmed by length. The full ordered log stays in the working store. |

All keys share a prefix for each installation (for example `rapd3:<site>:`), so one Redis server can serve several hubs, or sit next to other systems without clashing.

Result files are not sent through Redis. Messages are small JSON documents. Files are uploaded to the hub over HTTP, as before, or left on shared storage and referenced by path and checksum.

## What the hub does with it

- It records a claim, an outcome or progress in the working store before it acknowledges the message.
- A job is marked *lost* when its worker's heartbeat key has expired and its entry has been pending longer than the lease. The job is then queued once more or failed, according to the pipeline's rule. `XAUTOCLAIM` and `XPENDING` give the hub what it needs to find such jobs.
- After a restart the hub reads its consumer groups from their last acknowledged position. Running workers keep working and their messages wait in Redis. Before marking any job lost it waits one lease period.

## Security

Each kind of process gets its own Redis user, defined with ACLs and limited to its keys:

- a worker reads its own kinds' job streams and its control stream, and writes `worker-events` and its heartbeat key;
- a sender writes only `signals`;
- the publisher reads only `events`.

Redis traffic between hosts uses TLS. A worker therefore holds Redis credentials for its own user, but no database credentials and no site file.

## Considered options

- **HTTP between workers and the hub, no Redis in the core (ADR 0002).** Superseded by the maintainer's decision. Points in its favour: one message system for all of RAPD 3's processes; NE-CAT already runs Redis and its staff operate it; RAPD 2's beamline feeds are already Redis streams, so the sender passes messages from one Redis to another in the same form; and workers are handed jobs at once instead of polling. The maintainer's own reason is still to be written here.
- **Redis lists as in RAPD 2.** Rejected. A popped entry leaves no trace that it was taken, which is how 4 to 7% of RAPD 2's integrations could start and never finish with nothing recording it. Streams with consumer groups, plus the hub's job record, close that gap.
- **Redis pub/sub for events.** Rejected inside RAPD 3. A listener misses whatever is sent while it is away. A site can still publish on pub/sub channels through its own publisher where old listeners need it.
- **Redis as the job record itself (RQ, Celery).** Rejected. The job record stays in the hub's store next to the results it produces, where people search and are shown it.

## Consequences

- Every installation needs a Redis-compatible server next to the hub, including a personal one on a laptop. `pip install rapd3` alone no longer gives a working system, which changes ease-of-use target 1 (R 5.1). `rapd3` can start a local `redis-server` or `valkey-server` if one is on the PATH, but it does not bundle one.
- The core depends on the `redis` Python client (MIT).
- A worker reaches Redis, and reaches the hub over HTTP only to upload files. A machine behind a firewall needs both, or a TLS-terminating proxy.
- The hub needs no long-polling claim endpoint and workers need no polling: a blocked `XREADGROUP` hands a job to an idle worker as soon as the hub adds it.
- The publisher in a site package reads the `events` stream directly. At NE-CAT it reshapes the events for remote and the collection software, including the old pub/sub channels where their listeners still need them. Systems that can read a stream may follow `events` with their own read-only user and consumer group.
- At NE-CAT RAPD 3 should use its own Redis server, or at least its own key prefix and users, so that RAPD 2's queues and the beamline's streams are untouched while the two run side by side.
- Redis's licence, which changed in 2024, now matters to every installation. Valkey (BSD) can stand in, and the core uses only streams, consumer groups, expiring keys and ACLs, which both support.
- The lease logic still needs the kill tests of the design note (section 6.4): kill the worker, cut the network, restart the hub, restart Redis, cancel mid-job. Restarting Redis without persistence loses stream entries, so Redis must run with append-only persistence, or the hub must re-add every queued job it holds after Redis restarts. The hub does the second in either case.
