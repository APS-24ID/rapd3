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
  modified:     "<the master file's modification time, UTC>"
  sender_ref:   "<the sender's own id for this dataset>"
  beamline:     "<beamline>"
  session_id?:  "<record id>"              # if the sender knows it
  sample_id?:   "<record id>"
  crystal?:     "<crystal label>"
  group_name?:  "<dataset group name from the collection software>"
  header?:      { ... }                    # header values, if the sender has them
```

Paths are relative to the named storage location, so a worker that mounts it elsewhere still finds the files. The hub fills in what is missing (the session from the directory, the sample, the project) and records the dataset; the sender decides nothing. The command line's `rapd3 process` goes through the hub's HTTP interface, which puts the same message on the stream with `from: cli:<user>`.

## 4. A dataset signalled twice (decided 2026-12-01)

The hub knows a dataset by its storage location and the path of its master file. A second `complete` signal for a dataset it already holds makes no new dataset and no new standard jobs; the hub logs it and acknowledges the message. This covers a sender that restarts and sends again what it had not had confirmed, a beamline that sends twice, and `rapd3 process` on a file already processed.

- *A file collected again under the same name.* If the signal's `modified` is later than the one recorded, the hub treats it as a new dataset. The sender reads the time, because the hub may not see the storage.
- *Processing again on purpose.* That is a job with chosen settings (`rapd3 rerun <dataset>`, or the page), which P 3.3 already covers. `rapd3 process` on a known file says so and points there.

`sender_ref` is kept for tracing, not identity: the command line has none, and two senders could reuse each other's.

## 5. A job on its stream (decided 2026-12-01)

The hub offers a job with one message that carries everything a worker needs to start, so starting costs no request to the hub:

```
type: job.offer    v: 1    from: hub
body:
  job_id, attempt          # attempt counts up each time a lost job is queued again
  question, pipeline, pipeline_version?   # such as reduce, mxi-reduce
  settings: { ... }        # checked by the hub against the pipeline's input schema
  inputs:
    dataset: {storage, files}               # read in place
    artefacts: [{job_id, name, url, sha256}] # earlier jobs' outputs, fetched over HTTP (P 3.2)
  time_limit_s, deadline?
  labels: [...]            # what the job was routed by
```

The hub's store stays the record of the job; the offer is a copy. Every report a worker sends names `job_id` and `attempt`, so the hub can drop reports from a worker that was marked lost and came back after the job was queued again. A worker that takes an offer it cannot run, because it lacks the pipeline, the version or a label, reports `job.refused` rather than running it or leaving it pending.
