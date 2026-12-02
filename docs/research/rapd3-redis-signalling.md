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

## 3. The data-ready signal (decided 2026-12-01)

One message type, `signal.dataset`, on the `signals` stream. It carries a state, so that signals for data in progress can be added later without a new type (D 5.5); phase 1 sends only `complete`.

```
type: signal.dataset    v: 1    from: sender:<beamline> | cli:<user>
body:
  state:        "complete"                 # the only value in phase 1
  kind:         "snapshot" | "run"
  storage:      "<named storage location>" # where workers read the data (P 3.2)
  files:        ["<path to the NXmx master file>"]  # two for a snapshot pair
  sender_ref:   "<the sender's own id for this dataset>"
  beamline:     "<beamline>"
  session_id?:  "<record id>"              # if the sender knows it
  sample_id?:   "<record id>"
  crystal?:     "<crystal label>"
  group_name?:  "<dataset group name from the collection software>"
  header?:      { ... }                    # header values, if the sender has them
```

Paths are relative to the named storage location, so a worker that mounts it elsewhere still finds the files. The hub fills in what is missing (the session from the directory, the sample, the project) and records the dataset; the sender decides nothing. The command line's `rapd3 process` goes through the hub's HTTP interface, which puts the same message on the stream with `from: cli:<user>`.
