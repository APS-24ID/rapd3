# RAPD3 Redis signalling: initial design

*Started 2026-12-01 in an interview with the maintainer. It fills in what ADR 0003 left open: what each message carries and how the streams behave. Decisions are dated as they are made.*

## 1. The envelope (decided 2026-12-01)

Every entry on every RAPD3 stream (`signals`, `records`, `jobs:*`, `worker-events`, `control:*`, `events`) has the same top-level fields:

| Field | Meaning |
|---|---|
| `type` | What the message is, such as `signal.dataset-complete`, `job.claimed`, `job.progress` |
| `v` | The version of that type's shape. Versions count per message type, not per stream; a reader handles the versions it knows |
| `msg_id` | An id made by the sender, so a reader can recognise and drop a duplicate |
| `at` | When it was sent, UTC, ISO 8601 |
| `from` | Who sent it, such as `sender:<beamline>` or `worker:<name>` |
| `body` | Everything else, as one JSON document |

The header fields are plain stream fields, so `XRANGE` shows what a message is without parsing, and a reader can skip a type or version it does not know before parsing `body`. Nested data such as statistics stays in JSON. Redis does not record which user added a stream entry, so `from` is a claim, not a proof. What the access rules enforce is which streams each Redis user may write (ADR 0003), so a sender, which may write only `signals`, cannot pose as a worker. The local back end stores the same fields.

## 2. Which worker sent a report (decided 2026-12-01)

All workers write one shared `worker-events` stream. The hub accepts a report about a job only from the worker its claim names, and drops any other with a logged warning. A worker can still report falsely about its own jobs, which no layout would prevent. A stream per worker, which Redis would hold to its owner, and signed messages were considered and not taken for phase 1: the pool is machines staff set up, reached over TLS.
