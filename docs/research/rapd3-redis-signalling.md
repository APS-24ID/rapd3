# rapd3 Redis signalling: initial design

*Written 2026-12-01 and 2026-12-02 in an interview with the maintainer; the initial design is complete. Revised 2026-12-06 after a review of the phase 1 plan: per-worker report streams and confirmed finishes (ADR 0014), dataset identity (section 4), and inputs fetched by job and role (section 5). It fills in what ADR 0003 left open: what each message carries and how the streams behave. Decisions are dated as they are made.*

![rapd3's Redis signalling: who writes and reads each stream, and one dataset from signal to answer](figures/rapd3-redis-signalling.png)

*Drawn by `figures/make_signalling_figure.py`.*

## 1. The envelope (decided 2026-12-01)

Every entry on every rapd3 stream (`signals`, `records`, `feed:*`, `jobs:*`, `worker-events:*`, `control:*`, `events`) has the same top-level fields:

| Field | Meaning |
|---|---|
| `type` | What the message is, such as `signal.dataset-complete`, `job.claimed`, `job.progress` |
| `v` | The version of that type's shape. Versions count per message type, not per stream; a reader handles the versions it knows |
| `msg_id` | An id made by the sender, so a reader can recognise and drop a duplicate |
| `at` | When it was sent, UTC, ISO 8601 |
| `from` | Who sent it, such as `sender:<beamline>` or `worker:<name>` |
| `body` | Everything else, as one JSON document |

The header fields are plain stream fields, so `XRANGE` shows what a message is without parsing, and a reader can skip a type or version it does not know before parsing `body`. Nested data such as statistics stays in JSON. Redis does not record which user added a stream entry, so `from` is a claim, not a proof, kept for logs and display. What the access rules enforce is which streams each Redis user may write (ADR 0003), so a sender, which may write only `signals`, cannot pose as a worker, and a worker, which may write only its own report stream, cannot pose as another (section 2). The local back end stores the same fields.

## 2. Which worker sent a report (decided 2026-12-01, revised 2026-12-06)

Each worker writes its reports to its own stream, `worker-events:<worker>`, which only its Redis user may append to (ADR 0014). The hub reads all of them in one blocking `XREADGROUP`, adding a worker's stream when the worker is added and dropping it when the worker is removed. Which worker sent a report is the stream it arrived on, not `from`. The hub accepts a report about a job only from the stream of the worker holding it, and drops any other with a logged warning. A worker can still report falsely about its own jobs, which no layout would prevent.

*Revised 2026-12-06:* the first design had one shared `worker-events` stream and checked a report against the worker "its claim names". That check could only read `from`, which any worker can set, so one compromised worker could have reported for another. Signed messages were again not taken: the access rules give the same proof without keys on every worker.

## 3. The data-ready signal (decided 2026-12-01)

One message type, `signal.dataset`, on the `signals` stream. It carries a state, so that signals for data in progress can be added later without a new type (D 5.5); phase 1 sends only `complete`. *As built,* NE-CAT's sender sends the earlier states too.

```
type: signal.dataset    v: 1    from: sender:<beamline> | cli:<user>
body:
  state:        "complete"                 # see section 3.1 for the others
  kind:         "snapshot" | "run"
  storage:      "<named storage location>" # where workers read the data (P 3.2)
  files:        ["<path to the NXmx master file>"]  # two for a snapshot pair
  modified:     "<the master file's modification time, UTC>"
  sender_ref:   "<the sender's own id for this dataset>"
  beamline:     "<beamline>"
  source_ids?:  {"<system>": "<id>", ...}  # the beamline's own ids, such as its run id (section 4)
  series_unique_id?:   "<the detector's unique id for the series>"  # how outside systems know the data (added 2026-12-22)
  run_number?, puck?, sample_position?      # copied as the beamline gives them (ADR 0013)
  session_id?:  "<record id>"              # if the sender knows it
  sample_id?:   "<record id>"
  mount_seq?:   <the beamline's count of mounted crystals>  # added 2026-12-24
  crystal?:     "<crystal label>"
  group_name?:  "<dataset group name from the collection software>"
  header?:      { ... }                    # header values, if the sender has them
```

Paths are relative to the named storage location, so a worker that mounts it elsewhere still finds the files. The hub fills in what is missing (the session from the directory, the sample, the project) and records the dataset; the sender decides nothing. The command line's `rapd3 process` goes through the hub's HTTP interface, which puts the same message on the stream with `from: cli:<user>`. *As built (2026-12-13):* the hub records that dataset itself, and no message is sent.

### 3.1 The states (decided 2026-12-02)

| State | Sent when | Extra body fields |
|---|---|---|
| `started` | The detector has begun writing | `expected_frames`, the header values it has (oscillation, exposure, wavelength, distance) |
| `progress` | Frames have arrived, every so many frames or seconds as the sender chooses | `frames_written` |
| `complete` | All frames are written and the file is closed | `frames_written`, `modified` |
| `aborted` | Collection stopped early and the file was closed short | `frames_written`, `modified`, `reason?` |

For one dataset the order is `started`, any number of `progress`, then one of `complete` or `aborted`. Files named with the last replace those named earlier (ADR 0020). Only the last is required: a sender may go straight to `complete`, as phase 1's senders will. Files deleted or moved after collection are not signalled; that is about storage, which rapd3 does not watch.

**Anticipated and withdrawn (decided 2026-12-02).** Before collection, a sender may say what is coming:

| State | Sent when | Extra body fields |
|---|---|---|
| `anticipated` | The collection software has queued the dataset, such as the next sample in an automated queue | `kind`, `sample_id`, `expected_frames`, `expected_start`, the planned file path if known |
| `withdrawn` | An anticipated dataset will not be collected | `reason?` |

The full order is therefore: optionally `anticipated`, then `started`, any number of `progress`, and `complete` or `aborted`; or `anticipated` then `withdrawn`.

- *Why.* Everything rapd3 can prepare otherwise falls in the timed path to the 30-second mxi result: fetching and checking the project's model for DIMPLE, the free-R flags, choosing a GPU machine and keeping it free.
- *The hub only prepares.* It may fetch the model, check the project and hold an mxi worker free (section 6 makes that possible, since the hub assigns jobs). It never starts a job on an anticipated dataset, and makes no dataset record that a consumer or the shared record would show as data.
- *It may not happen.* `withdrawn` cancels it; without one, it expires if no `started` follows within a site-set time, 30 minutes by default. Either way a held worker is released.
- *Matching.* By the planned path when the sender knows it; otherwise `sender_ref` links the anticipated signal to the later ones, the one place `sender_ref` is used for matching.

### 3.2 What the hub does with each state in phase 1 (decided 2026-12-02)

Processing during collection stays out for now (R 11.1 decision 12).

| State | The hub | Event |
|---|---|---|
| `anticipated` | Prepares (section 3.1). *As built:* noted, and dropped after 30 minutes with no `started`; fetching inputs and holding a worker are still to come | `dataset.anticipated` |
| `withdrawn`, or an anticipated dataset that expires | Releases what it prepared | `dataset.withdrawn` |
| `started` | Records the dataset as *collecting*; no jobs | `dataset.collecting` |
| `progress` | Updates the frame count; no jobs | `dataset.progress` |
| `complete` | Records the dataset; the planner starts the standard jobs | `dataset.complete` |
| `aborted` | Records the dataset as aborted. The planner treats it as complete when `frames_written` meets the pipeline's minimum, which the pipeline's input schema states, so a short run is still integrated; otherwise no jobs. *As built:* no jobs start on an aborted dataset yet | `dataset.aborted` |

The page can show "collecting, 1,200 of 3,600 frames" with nothing processing yet. Progress events go out like any other, but once a newer one exists for the same dataset the hub drops the older ones from its table, so they do not flood the event log. The planner rules (ADR 0004) already listen for a signal arriving; they are told its state, which is how a later pipeline can start during collection without a change to the core.

### 3.3 States out of order (decided 2026-12-02)

- A state behind the dataset's current one, such as a redelivered `progress` after `complete` or a second `started`, is dropped and logged.
- `complete` after `aborted` is the sender correcting itself: the dataset becomes complete and the planner is told, so it starts any standard job not already started. `aborted` after `complete` is dropped and logged as a sender fault; results already made stand.
- `started` or `complete` with no `anticipated` before it is normal; there is nothing to match.
- A `progress` whose frame count is lower than the last one is dropped as stale.
- Section 4 still holds: a later modification time on a complete dataset makes a new dataset.

### 3.4 A picture of the crystal (added 2026-12-24)

`signal.picture` carries a picture taken before a collection, with its bytes (ADR 0024). Only the first four fields and `sha256` are required.

```
type: signal.picture    v: 1    from: sender:<beamline>
body:
  record_id:    "<the sender_ref of its collection>"
  beamline:     "<beamline>"
  taken_at:     "<UTC, ISO 8601>"
  content:      "<the JPEG or PNG, base64, at most 2 MB before encoding>"
  sha256:       "<of the picture>"
  point?, mount_seq?, action?, kind?, session_id?, sample_id?, series_unique_id?, name?
  omega?, kappa?, phi?, zoom?
  um_per_px?:   [x, y]
  beam_px?:     [x, y]                     # where the beam goes through, from the top left
  sample_um?:   [x, y, z]
  dark?:        true | false
```

The hub's event is `picture.added`, with the picture's id and no picture.

## 4. Which dataset a signal is about (decided 2026-12-01, revised 2026-12-06)

A dataset has its own rapd3 id, given when its first signal arrives; jobs, results and the ledger refer to that id. Where its files are is a list of **locations**, each `{storage, key, original | copy, added}`; in phase 1 there is only the original, and phase 3's copy step adds entries (P 3.2, decision 27). A signal reports one location, the one the sender sees.

The hub matches a signal to a dataset it already holds by the sender's source and its own id when it has one (`beamline` with `source_ids`), and otherwise by the original location and master path. *Revised 2026-12-06:* before, location and path were the dataset's identity, so a copy in a second location would have looked like a second dataset.

A second `complete` signal for a dataset it already holds makes no new dataset and no new standard jobs; the hub logs it and acknowledges the message. This covers a sender that restarts and sends again what it had not had confirmed, a beamline that sends twice, and `rapd3 process` on a file already processed.

- *A file collected again under the same name.* If the signal's `modified` is later than the one recorded, the hub treats it as a new dataset. The sender reads the time, because the hub may not see the storage.
- *Processing again on purpose.* That is a job with chosen settings (`rapd3 process` with other settings, or `POST /jobs`; `rapd3 rerun` was not built), which P 3.3 already covers. `rapd3 process` on a known file says so and points there.

`sender_ref` is kept for tracing, not identity: the command line has none, and two senders could reuse each other's. The exception is linking an anticipated dataset whose path was not known (section 3.1).

## 5. A job on its stream (decided 2026-12-01)

The hub offers a job with one message that carries everything a worker needs to start, so starting costs no request to the hub:

```
type: job.offer    v: 1    from: hub
body:
  job_id, attempt          # attempt counts up each time a lost job is queued again
  question, pipeline, pipeline_version?   # such as reduce, mxi-reduce
  settings: { ... }        # checked by the hub against the pipeline's input schema
  inputs:
    dataset: {dataset_id, storage, files}   # the one location this worker reads, chosen by the hub (section 4)
    artefacts: [{job_id, role, name, sha256, size,
                 fetch | {storage, key}}]   # small: fetched by job and role over HTTP; large: read from the results location (P 3.2)
  time_limit_s, deadline?
  priority                 # as the hub ranked it
```

The hub's store stays the record of the job; the offer is a copy. Every report a worker sends names `job_id` and `attempt`, so the hub can drop reports from a worker that was marked lost and came back after the job was queued again. A worker fetches a small input with `GET /jobs/<job_id>/inputs/<role>`, and its HTTP credential reaches only the job it holds (ADR 0014). A worker that takes an offer it cannot run, because it lacks the pipeline, a program at the minimum version or the storage location, reports `job.refused` rather than running it or leaving it pending.

## 6. How a job reaches a worker (decided 2026-12-01, revised 2026-12-02; amends ADR 0003)

The hub assigns jobs; workers do not pull from shared streams.

1. A worker sends `worker.ready` on its `worker-events:<worker>` stream when it starts, after each job and when a probe finds that its programs, or the storage it can read, changed (storage added 2026-12-29: `storage` names only what it can read just then, and `unread` the rest, with why; ADR 0026). It carries the pipelines it takes, what it has (programs with versions and paths, cores, memory, GPU), the storage locations it reads with where it mounts each, its rank and its minimum priority, and its latest benchmark per pipeline with the program versions it was measured with (added 2026-12-05; ADR 0006 as amended).
2. Whenever a worker becomes idle, a job is queued or a hold runs out, the hub takes waiting jobs in priority order and offers each to the best qualifying idle worker, adding a `job.offer` to `jobs:<worker>`, which only that worker's Redis user can read. Which workers qualify, the rank order and the hold are in ADR 0006 and the phase 1 plan, section 3.2.
3. The worker, waiting on its stream with a blocked `XREADGROUP`, receives it at once.

This puts every scheduling choice in one place, the hub, which already decides what runs: priority at any number of levels, the standard-first rule, waiting for another job, ADR 0005's limit on combine jobs, and matching on pipeline, programs, storage and rank (ADR 0006). ADR 0003's stream for each kind and label, pulled by idle workers, is dropped, with its separate urgent streams: a job needing several labels would have needed a stream for each combination, and a worker reading several streams at once gets whichever entry is there, not the most important. The cost is one more message before a job starts, a few milliseconds. A worker never receives a job it cannot run; `job.refused` stays as a safety check.

## 7. What a worker reports (decided 2026-12-01, revised 2026-12-06)

On its own `worker-events:<worker>` (section 2). Every `job.*` message names `job_id` and `attempt`.

| Type | When | Body |
|---|---|---|
| `worker.ready` | At start, after each job, and when a probe finds a change | Pipelines it takes, what it has (programs with versions and paths, cores, memory, GPU), storage locations and mounts, rank, minimum priority, its benchmark per pipeline, and any `abandoned` offers (section 8) |
| `job.claimed` | On receiving an offer, before starting | — |
| `job.refused` | The offer cannot be run (a safety check) | Reason |
| `job.progress` | A step starts or finishes | Step name, `started` or `finished`, and on `finished` a `summary_partial`: the question's summary model with the fields reached so far (the cell after indexing, the statistics after scaling), checked for types only; optionally a log tail (`rapd3-result-summary.md` section 6) |
| `job.finished` | Once, at the end | Outcome (`succeeded`, `negative`, `failed` or `cancelled`), the summary with its `summary_version`, display blocks, the files by role (`{role, name, sha256, size, format, where}`), provenance, and the reason if it failed. The hub validates all of it and computes the record hash (`rapd3-result-summary.md`; ADR 0007) |
| `worker.stopping` | On a clean shutdown | Whether it is giving up a job |

The hub answers a `job.finished` with `job.recorded {job_id, attempt}` on `control:<worker>` once it has validated and recorded the result.

At the end of a job the worker uploads its small files over HTTP and copies its large ones to the results location (P 3.2), then sends `job.finished` naming them, then waits for `job.recorded`. Only then does it acknowledge the offer on `jobs:<worker>` and send `worker.ready`. Until it is confirmed, it sends `job.finished` again every 30 seconds and on reconnecting; the hub treats a repeat with the same job and attempt as the same report. A job therefore counts as done only once the hub has recorded its result and files (ADR 0014, *revised 2026-12-06*; before, the worker acknowledged straight after sending, and a `job.finished` lost in a Redis restart left the job running for ever). *Lost* is not a message: the hub concludes it from the heartbeat (section 8).

## 8. Heartbeats and lost jobs (decided 2026-12-01)

- **The key.** `hb:<worker>` holds `idle` or `<job_id>:<attempt>`. The worker renews it every 5 seconds with a 15-second expiry, so three missed renewals make it vanish. Both are defaults a site can change.
- **Lost.** The hub checks every few seconds. When a worker's key has gone and its offer is still unacknowledged, the job is *lost*. So is a job the hub holds as running on a worker whose key names another job or `idle` (*added 2026-12-06*, ADR 0014): the hub's records and the worker disagree, whatever the cause. In either case the pipeline's rule decides whether it is queued once more, as a new attempt, or failed. After the hub itself restarts it waits one expiry period before judging any worker (ADR 0003).
- **A worker that restarts.** On start it looks for offers it had not acknowledged. It does not run them: it acknowledges them and lists them as `abandoned` in its `worker.ready`, and the hub marks those jobs lost at once rather than waiting for the key to expire.
- **A worker that was cut off and comes back.** If the job was marked lost and queued again meanwhile, the old worker's reports name the old attempt. The hub drops them and sends `job.cancel` on that worker's `control:<worker>` stream; the worker stops the job and reports ready.
- **Time limit.** A job past its `time_limit_s` is cancelled the same way and marked *failed* with the reason "time limit". It is not *lost*: its worker was still answering.

## 9. Cancelling (decided 2026-12-01)

- **Not yet given to a worker.** The hub marks the job *cancelled*; no message is sent.
- **Given to a worker.** The hub sends `job.cancel` {job_id, attempt, reason} on `control:<worker>`, which the worker reads alongside its job stream. The worker stops the pipeline, ending the program's whole process group so no child program is left running, uploads the logs so far, sends `job.finished` with outcome `cancelled`, and on `job.recorded` acknowledges the offer and sends `worker.ready`.
- **No answer in 30 seconds.** The hub marks the job cancelled anyway and gives that worker nothing new until it sends `worker.ready` again.
- **Jobs waiting on it**, such as a DIMPLE waiting for its mxi, are cancelled too, since they cannot run without it. A cancel for a time limit is recorded as *failed* (section 8), and the jobs waiting on it are cancelled.

## 10. Events (decided 2026-12-01)

The hub writes each event to its table first, then to the `events` stream, so both hold the same thing.

```
type: event.<kind>    v: 1    from: hub
body:
  seq:        <the event's number in the hub's table; also its Server-Sent Events id>
  dataset_id, job_id?, attempt?, question?, pipeline?, standard: true|false
  session_id, group_id, project_id?, sample_id?   # for deciding who may see it
  ...what the kind carries
```

| Kind | Carries |
|---|---|
| `dataset.anticipated`, `dataset.withdrawn` | What is expected, or why it will not come (section 3.2) |
| `dataset.collecting`, `dataset.progress` | Frames expected and written |
| `dataset.complete`, `dataset.aborted` | Beamline, kind (snapshot or run), files, frames written, what the hub matched it to, and the beamline's identifiers from the signal: storage location, master file path, run number, puck, sample, position and any source ids (added 2026-12-05, so outside systems can match a result to the run they show) |
| `job.queued` | Priority, what it waits for |
| `job.waiting` | Why no worker has taken it: workers that take it are busy, or none in the pool takes it, with what is missing (pipeline, program, version below minimum, GPU, storage location). Sent when the reason changes |
| `job.started` | The worker's name |
| `job.step` | Step name, started or finished, and the partial summary |
| `job.finished` | Outcome (including `cancelled`), the summary, files by role with URLs, the result's record id in the shared record and its record hash |
| `ledger.head` | The ledger's latest `seq` and entry hash, daily and on demand (ADR 0007). It has no dataset or group; any reader may see it |
| `job.lost` | Whether it was queued again, and the host the retry avoids |
| `pool.versions_changed` | A worker's programs changed, or are below a pipeline's minimum: the worker, its host, each program's old and new version. For staff only; it has no dataset or group |

`dataset_id` and the people fields are absent on `pool.*` events, which only staff receive. They are absent on `ledger.head` too, which carries nothing private.

`standard` marks the job whose result is the answer for the collection software, so a consumer that wants only answers watches for that. `group_id` is on every event so that consumers such as remote and the hub's filter for Server-Sent Events can decide who may see it without a lookup. Events carry summaries, never whole files.

## 11. How long streams keep entries (decided 2026-12-01)

Redis holds everything in memory, so each stream has a rule. Both periods below are site settings.

- **Streams the hub reads** (`signals`, `records`, each `worker-events:<worker>`). The hub trims each up to the last entry it has acknowledged, never further. If the hub is down for a day, signals wait. A length cap (`MAXLEN`) is not used here: it could drop signals nobody has read, which is the kind of silent loss rapd3 is built to end.
- **A worker's `jobs:<worker>` and `control:<worker>`.** The hub trims them up to what the worker has acknowledged, and deletes both, with the heartbeat key, once the worker has been gone for a set period (7 days by default).
- **`events`.** Trimmed by age, 7 days by default. The hub's table stays the complete log. A consumer whose last-seen id is older than the stream's oldest entry has missed something: it catches up from the hub over HTTP (`GET /events?after=<seq>`, the feed the hub's Server-Sent Events use), with its own service credentials, then returns to the stream.

## 12. Record changes from a feed (decided 2026-12-01)

*Replaced 2026-12-23 (ADR 0021):* a connector sends records over HTTP (`docs/connector.md`), and the `records` and `feed:<name>` streams were not built. The rules below for what a record change does still hold.

On the `records` stream, from a site's feed adapter to the hub.

```
type: record.upsert    v: 1    from: feed:<name>
body:
  kind:        "user" | "group" | "membership" | "session" | "project" | "sample"
  record_id:   "<the feed's ObjectId>"   # kept as rapd3's record id (ADR 0001)
  feed_updated_at: "<when the feed last changed it>"
  fields:      { ...only the fields this feed owns }

type: record.retire    v: 1    from: feed:<name>
body:  kind, record_id, feed_updated_at
```

- **The feed owns the fields it sends** (decided 2026-11-28). The hub overwrites those and keeps what rapd3's users added.
- **The newest wins.** An upsert older than the recorded `feed_updated_at` is dropped, so a replayed or late message cannot undo a newer change.
- **Retired, never deleted.** A record the feed removes is marked retired: offered for no new work, but kept for the results that refer to it. A retired membership takes away the person's access.
- **A full resend is harmless.** The adapter may send everything again, for instance when it starts; the two rules above make that safe.

### 12.1 Asking a feed for one record (decided 2026-12-03)

When a signal names a session or sample the hub does not have, the hub places the dataset with the bare id, lets processing start, and asks the feed for that record on the feed's own stream, `feed:<name>` (`rapd3-necat`'s is `feed:necat`):

```
type: feed.fetch    v: 1    from: hub
body:  kind, record_id, reason: "signal" | "reference"
```

- **The adapter answers on `records`** with an ordinary `record.upsert`, so the hub handles it as any other change. A record the feed does not hold gets no answer; the hub lists the id for staff if it is still missing after the next full comparison.
- **Nothing waits on the answer.** Until the session is known the dataset is visible to staff only; access follows when the record arrives (`rapd3-people-and-samples.md` section 4.3).
- **Repeats are harmless.** The hub asks once per id until the record arrives or the next full comparison, and the adapter's answer is an upsert.

## 13. The signal that goes out (decided 2026-12-02)

The core defines no outward message beyond the events of section 10.

- **The answer** is `event.job.finished` with `standard: true`: the result the collection software waits for, sent as soon as the standard job ends, whatever else is still running. In phase 1 that is the mxi result. DIMPLE and the later integration pipelines (phase 3) send their own `job.finished` with `standard: false`.
- **No separate answer stream.** Outside systems read `events` with a read-only user and take what they want, or a site's publisher reshapes events for a system that cannot read the stream. *Revised 2026-12-05 (ADR 0013):* nothing is written in RAPD 2's channels or shapes; at NE-CAT remote reads the stream itself. *Amended 2026-12-22 (ADR 0019):* remote reads the outlet's dataset summaries, on a stream of their own.
- **What each outside system receives at NE-CAT** is decided (P 8.1, decision 25): remote follows `job.step` and `job.finished` and filters by session; necat-stats reads the shared record. Every result produces one `job.finished` event, sent within moments of the hub recording it. *Amended 2026-12-22 (ADRs 0016, 0019):* remote reads the dataset summaries and necat-stats the outlet's records.

## 14. Housekeeping (decided 2026-12-02)

1. **One hub per installation.** It reads its streams through consumer group `hub` as consumer `hub`. A second hub on the same prefix refuses to start: the hub holds a lock key, `hub-lock`, with an expiry it renews. A standby hub for failover is out of phase 1.
2. **A crash between saving an event and sending it.** The hub writes an event to its table first. On restart it compares the newest `seq` on the `events` stream with its table and adds what is missing, in order. A consumer may see an event twice but never misses one, and drops repeats by `seq`. *Not yet built (2026-12-24):* until it is, a consumer that sees a gap in `seq` reads the hub's log, as the copier does.
3. **A crash after acting on a message but before acknowledging it.** The message is delivered again, and every handler is safe to repeat: signals by source id or by original location and path (section 4), upserts by `feed_updated_at` (section 12), worker reports by job, attempt and the job's current condition.
4. **The local back end**, a SQLite file on one machine, implements the same operations: add, read through a group, acknowledge, list pending, trim, expiring keys. One test suite, the kill tests included, runs against both back ends.
5. **Names.** Every key carries the installation's prefix (ADR 0003): `rapd3:<site>:signals`, `rapd3:<site>:jobs:<worker>`, `rapd3:<site>:hb:<worker>` and so on.
6. **Acting again after a restart (added 2026-12-14).** On starting, the hub reads its own pending entries on `signals` and every worker's report stream and acts on them again before reading new ones (item 3). A sender does not send a signal twice, so without this a signal read just before a crash would be lost. *Since 2026-12-24* it may, after a change of master (item 8).
7. **Redis restarting (added 2026-12-14).** rapd3 requires Redis to keep its append-only file. The hub watches Redis's run id; when it changes, the hub gives workers one heartbeat expiry before judging any job lost, as after its own restart, and makes again any worker's Redis user that Redis forgot, from the sha256 of its password, which the hub keeps (Redis accepts a password by its hash). The hub's own user is the administrator's to keep, in an ACL file or the configuration. *Amended 2026-12-20 (ADR 0003):* the hub no longer makes users. An administrator makes each on every server; the hub checks every minute, and after a failover, and warns when a server lacks one.
8. **Redis away, or its master changed (added 2026-12-23).** Each operation is tried again for up to a minute, and through Sentinel each try asks where the master is now, so a read that was waiting on the old master moves to the new one. A read whose connection failed may have been answered with entries that never arrived; they are pending for the reader, so it reads its pending entries again at once, and the hub does the same after any failure of its loop (item 3 makes this safe). A worker whose loop fails stops the job it was running, holds nothing, and tells the hub the job was abandoned, as after a restart. The hub goes on if it cannot renew `hub-lock`: the lock in its database decides. A sender keeps a signal it could not send and sends it when its entry is read again. What a replaced master took and never passed on is lost to Redis. The outlet looks in the stream for the summaries it sent and sends again those that are gone (ADR 0019). A sender sends the signals of its last 10 minutes again, in order, when the master has changed or a connection to it was lost, and once more 15 s later; the hub drops those it has (*added 2026-12-24*). The outlet too looks a second time 15 s later. A lost offer shows in the worker's heartbeat, and the job is queued again; a lost `job.finished` is sent again until it is confirmed. So nothing asks Redis to confirm that a replica holds a write (`WAIT`). Two gaps remain: a sender that itself restarts during the failover does not send its last signals again, and an entry lost from `events` is not added again, so a consumer that sees a gap in `seq` reads the hub's log.

## 15. Summary of streams and keys

| Key (after the prefix) | Written by | Read by | Messages |
|---|---|---|---|
| `signals` | Senders; the hub for `rapd3 process` | Hub | `signal.dataset`, in six states (section 3.1) |
| `records` (not built: ADR 0021) | Feed adapters | Hub | `record.upsert`, `record.retire` |
| `feed:<name>` (not built: ADR 0021) | Hub | That feed's adapter | `feed.fetch` |
| `jobs:<worker>` | Hub | That worker | `job.offer` |
| `control:<worker>` | Hub | That worker | `job.cancel`, `job.recorded` |
| `worker-events:<worker>` | That worker | Hub | `worker.ready`, `worker.stopping`, `job.claimed`, `job.refused`, `job.progress`, `job.finished` |
| `hb:<worker>` (key) | That worker | Hub | `idle` or `<job_id>:<attempt>` |
| `events` | Hub | Copier, read-only consumers | `event.<kind>` (section 10) |
| `outlet` | Outlet | Readers outside rapd3, such as remote | `outlet.summary` (ADR 0019) |
| `outlet:hb`, `sender:hb` (keys) | Outlet, sender | Hub, for the Infrastructure page | What each does, and how far it has got |
| `hub-lock` (key) | Hub | Hub | Lock holder |

## 16. Left open

- ~~**What NE-CAT's outside systems receive**~~ and in what shape. *Decided 2026-12-05* (P 8.1, decision 25; ADR 0013): remote and necat-stats read the `events` stream and the shared record themselves from M6; no publisher in phase 1. *Amended 2026-12-22 (ADRs 0016, 0019):* they read the outlet's records and dataset summaries.
- **How the NE-CAT sender learns a run is complete** from the beamline's streams, and so how it fills `modified`, `session_id` and `sample_id` (P 8.2, item 8).
- ~~**The result summary's shape**~~ for each question. *Decided 2026-12-02* in `rapd3-result-summary.md`, for the two questions phase 1 builds.
- **A standby hub.** Out of phase 1 (section 14).
- **Processing during collection.** The states for it now exist (section 3.1) and the planner is told each one, but no pipeline acts before `complete` or `aborted` (R 11.1 decision 12).
- **A job offered before its data (added 2026-12-12).** On `anticipated` the hub holds an mxi worker free (section 3.1), but tells it nothing, so the worker still starts cold when `complete` arrives: scratch folder, mxi started, GPU set up, model fetched. The proposal: the hub offers the job at `anticipated`, marked as waiting for data, with the planned path, the header values and the inputs still to come. The worker claims it, does everything that needs no frames, and waits on `control:<worker>` for the hub's word that the data are ready, or for the job's cancellation on `withdrawn` or expiry, which ends it without a result. Open: the message for "data ready" and the job state for waiting; whether a waiting job counts against the worker's heartbeat and lost-job rules (section 8); and whether to hold only for standard-priority datasets, since a held worker is idle. Worth settling with processing during collection, which needs the same job waiting on a worker for `progress` signals. Whether it pays for itself in the 30-second target depends on M0(a)'s measurement of a cold against a warm start; at 24-ID-C on 2026-12-07 the collection software's `requested` came about 7 s before `running` and 15 s before `success` for a 600-frame run.
- **The numbers** (heartbeat 5 s and 15 s, cancel grace 30 s, events kept 7 days, workers forgotten after 7 days) are first guesses for M4's failure tests to check.
