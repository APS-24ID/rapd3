# No Redis in the core; Redis only at the edges of a site that uses it

*Superseded on 2026-11-30 by ADR 0003: Redis carries the messages between RAPD 3's own processes.*

RAPD 2 uses Redis for its job queues, for returning results, for live updates to the web page and for process heartbeats. RAPD 3 does none of these through Redis. Workers claim jobs from the hub over HTTP and hold a lease on each, upload results over HTTP and send heartbeats the same way. Live updates come from the hub's ordered record of events. RAPD 3's core therefore needs no Redis server and installs with `pip` alone, and a compute machine needs no Redis credentials.

Redis stays where a site's other systems already use it, in code outside the core. At NE-CAT the sender reads the beamline's image and run streams from Redis and signals the hub. If remote or the collection software want RAPD 3's events on Redis, a publisher in the NE-CAT site package writes them to a Redis stream, where each consumer keeps its own position and can catch up after a disconnect.

## Considered Options

- **Redis as the core's message system, as in RAPD 2.** Rejected. It adds a server to every installation and puts site credentials on every worker. A popped list entry also leaves no record that a job was taken: in RAPD 2, 4 to 7% of integrations start and never finish, and nothing records that. Making Redis reliable for jobs would mean building a job system on it anyway.
- **Redis for speed alone.** Rejected. A Redis message takes well under a millisecond and an HTTP claim a few milliseconds, against a 30 to 60 second target for the whole chain. At a few hundred jobs on a busy day, one hub process is enough.

## Consequences

- Taking work, reporting progress and returning results all go through the hub's HTTP interface, so a worker talks only to the hub.
- Systems that listen on Redis get RAPD 3's events through a site package's publisher, not from the core. A site without Redis needs no such code.
- Redis's licence, which changed in 2024, is a site's concern and never a requirement of the public packages. Valkey, a BSD-licensed fork, can stand in wherever a site prefers it.
