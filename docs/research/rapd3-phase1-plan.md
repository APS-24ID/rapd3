# rapd3: plan for the first phase

*Plan, 2026-11-28, with the maintainer's answers of the same date worked in (section 8), and revised on 2026-11-29 for the maintainer's reading of the requirements: rapd3 waits to be told what to process, and processing code is split into wrappers and pipelines (section 2). Revised again on 2026-11-30: Redis carries the messages between rapd3's own processes (ADR 0003, section 8.1 decision 6), and a review of this plan was worked in with the maintainer's answers (section 8.1, decisions 7 to 11). Later decisions, through 2026-12-05, are worked in where each is recorded in section 8.1 (decisions 12 to 27). It follows the goals the maintainer set on that date. The requirements are in `rapd3-what-it-does.md` (cited below as R) and the design is in `rapd3-rebuild.md` (cited as D). Where this plan departs from either, section 2 says so.*

Statements about RAPD 2 and other projects carry a source. Everything about what to build, in what order and how long it takes is my recommendation or inference, and the maintainer decides.

---

## 1. The phase in brief

**What phase 1 delivers.** A new, separately installed system that takes a completed dataset, integrates it with mxi, runs DIMPLE on the result when the project has a reference model, and tells every interested party what is happening while it runs and when it finishes. It keeps its own records of users, groups, sessions, projects and samples, which NE-CAT's remote system can fill but which rapd3 can also create and edit by itself. It runs its jobs on a pool of dissimilar computers, each of which says what kind of work it is for.

**The goals as given, in order.**

1. A system for managing users, groups, projects, samples and related records. NE-CAT's remote system can feed it; rapd3 can create and edit on its own.
2. A simple way to launch jobs on dissimilar hardware, made so that particular machines can be given particular kinds of processing.
3. The first processing goal: integration by mxi followed by DIMPLE. *As set on 2026-11-30:* the mxi result within 30 seconds of the dataset being announced, then a full DIMPLE run as fast as possible (section 3.3). The maintainer has confirmed these are aims to work toward, not conditions for the phase being finished. (The goal was first given as under 60 seconds for the whole chain, 30 if possible.)
4. Results broadcast to consumers while processing runs and when it finishes. *Decided 2026-12-05:* to NE-CAT's outside systems in M6, phase 1b (the part of phase 1 that follows M5's trial), after the trial beside RAPD 2 (decision 25).
5. RAPD 2's existing wrapping of crystallography software is the starting point for the new versions, with the emphasis on robustness and speed.

**What comes after phase 1** (section 7; *revised 2026-12-05*, decision 26): phase 2 is snapshots, with indexing and strategy, so that RAPD 2 can be retired; then moving data to storage that is on site but outside the local network, so that several integration pipelines can run there; then choosing the best dataset or datasets; then structure determination and fragment-screening workflows.

![rapd3's first deliverables: on the data-ready signal, phase 1 (mxi within 30 s, then a full DIMPLE run, first priority, on GPU and CCP4 machines) and phase 3 (every integration pipeline, lower priority, on storage outside the local network) start together, and each result is signalled out](figures/rapd3-first-deliverables.png)

*Drawn by `figures/make_deliverables_figure.py`.*

**What phase 1 is not.** It does not replace RAPD 2 at NE-CAT. Snapshots with indexing and strategy, which are about 54,000 of RAPD 2's 75,000 results a year (R 6.2), are not among the phase 1 goals, so RAPD 2 keeps running throughout. *Decided 2026-12-05:* snapshots are phase 2, straight after phase 1 (decision 26).

**Size (my inference, section 6).** About 50 to 75 person-weeks, which is about 11.5 to 17.5 person-months for one developer working on nothing else. The figure rose on 2026-11-30, after a review, by adding the work of deploying and running at NE-CAT, moving files between jobs, copying results to users' directories, and a larger first measurement, and by raising rows that were lighter than the design note's; on 2026-12-02 the result contract and its ledger added 2 to 4. The first thing that can be shown, a single machine that reduces a dataset and reports progress live, is about five to six and a half months in.

---

## 2. What these goals change

The first four rows are points where the phase 1 goals depart from the earlier documents. I have not edited those documents for them; this section is the record until the maintainer confirms. The last four rows were decided on 2026-11-29 and 2026-11-30, and the earlier documents have been revised to match.

| Earlier position | Now |
|---|---|
| rapd3 does not manage identities and is not the origin of sample information; it keeps copies of what NE-CAT records (R 4; R 11, decisions 8 and 9). | rapd3 has its own records of users, groups, projects and samples and can create and edit them. NE-CAT's remote system is one source that feeds them. Field names still follow the Authenticator's schemas (R 11, decision 8), so the feed is a copy and not a translation. |
| The first tools are thin new wrappers; of RAPD 2's science code only index-plus-strategy is ported (D 7.2). | RAPD 2's wrapping is the starting point for each new wrapper and pipeline. For phase 1 that means RAPD 2's `mxi` and `dimple` pipelines, rebuilt for robustness and speed (section 3.5). |
| Compute machines share storage with the beamlines, and a worker with no shared storage is an open question (R 11, decision 5; D 6.5). | Still true in phase 1. Phase 3 (section 7) makes a worker on other storage a planned feature, so phase 1 must not assume one path fits every machine (section 3.2). |
| The first release centres on snapshots and reduction, with structure solution built afterwards (D 8.1). | Phase 1 centres on reduction by mxi followed at once by DIMPLE. Snapshots are not in it. |
| rapd3 watches the beamline, through a watcher in the site package (R 1; D 5.5). | rapd3 waits to be told that data are ready to process. What tells it is a separate program, not part of rapd3's core: the command line, or a sender at the beamline that lives in the site package (decided 2026-11-29). |
| The hub's database is private to it; outside systems get events only (D 5.0, D 5.3). | The hub keeps a private store and also writes a shared, permanent record that other systems read but cannot change, with a version on every record and ids shared across systems (decided 2026-11-29; section 3.4). |
| A tool is one folder of Python that both runs its programs and answers its question (D 5.2). | Two layers. A *wrapper* knows one crystallography program; a *pipeline* answers a question by using wrappers (decided 2026-11-29; section 3.5). |
| Workers reach the hub over HTTP and the core needs no Redis (D 5.3, D 6.4; ADR 0002). | Redis carries every message between rapd3's own processes: signals, jobs, claims, heartbeats, progress, results and events. People still reach the hub over HTTP. A single machine uses a local back end on SQLite and needs no Redis; a pool of machines needs a Redis or Valkey server (decided 2026-11-30; ADR 0003). |

Unchanged and relied on here: no Slurm; one job per worker (a machine may run several, section 3.2); built alongside RAPD 2; `pip install`, with no MongoDB, Redis, conda, CCTBX or Node needed by the core on one machine (a pool needs Redis: ADR 0003); work starts when the file is complete; NXmx input; the hub and worker arrangement of D 5.

---

## 3. What gets built

Five parts, one for each goal. The terms are the design note's: the **hub** is the one service that holds the records and the queue; a **worker** is the small program on each compute machine that takes a job and runs it; a **wrapper** is the code that knows one crystallography program; a **pipeline** is the code that answers one question by using wrappers. Something outside the core *signals* the hub that data are ready; the hub does not watch for data itself.

### 3.1 Records of people and samples (goal 1)

**Which records.** Users, groups and each user's membership of groups; sessions (a group's block of time at a beamline); projects; samples; and files attached to a project, which is where a reference model lives. A sample's puck name and position are fields on the sample. A project is not tied to a session: its samples are collected over as many sessions as it takes, and a project's page gathers the datasets and results from all of them. The Authenticator's records already allow this, since both a project and a sample hold a list of session ids (`session_ids` in `src/projects/schemas/project.schema.ts:147` and `src/samples/schemas/sample.schema.ts:98`). Dewars, pucks as records of their own, shipping and uploaded spreadsheets stay with NE-CAT's systems. This matches the Authenticator's set of record types (verified in its repository at commit `944e0d0e`: `users`, `groups`, `sessions`, `projects`, `samples`, `pucks`, `dewars`, `uploads` under `src/`) less the shipping side.

**Field names.** The Authenticator's, as decided (R 11, decision 8). Two fields rapd3 needs are not in those schemas today, a ligand on the sample and an optional group name on the sample (R 11, decision 9). rapd3 has them from the start, and they are simply empty in records fed from NE-CAT until the Authenticator gains them.

**Create and edit.** Through the hub's HTTP interface, and so through the web page, the command line and agents alike. Every change is recorded with who or what made it and when, so a record's history can be read.

**The feed.** The hub offers one operation per record type: "here is this record from source X with X's id; create it or bring it up to date". People and agents call it over HTTP; a site's adapter sends it as a message on the Redis `records` stream (ADR 0003). For NE-CAT, a small adapter in the site package reads the remote system and sends that message. *Decided 2026-12-03 (section 8.1, decision 19; `docs/adr/0009-necat-feed-reads-the-authenticators-database.md`):* it reads the `remote` database directly with a read-only user limited to six collections, follows change streams for each change as it happens, and runs a full comparison at start-up and nightly. It writes nothing back. Before, the choice between this and the Authenticator's HTTP interface was open, with reading on a timer.

**When the feed and a local edit disagree (decided).** Each record remembers its source. A record that came from a feed is brought up to date by the feed in the fields the feed sends, and rapd3 may edit the remaining fields; a record made in rapd3 is edited freely and never touched by a feed. This keeps one answer to "which system is right about this field".

**Who may see what.** By group, as now. The access rules in RAPD 2's agent layer (`src/agent/ops/authz.py`) move into the hub (D 5.3).

**Sign-in (decided).** In phase 1 rapd3 stores no passwords. At NE-CAT a person signs in through the Authenticator's own OpenID Connect provider, on its `oauth` branch, and the token's subject is the Authenticator's user id, which is rapd3's user id for a fed user (`docs/adr/0010-necat-sign-in-through-the-authenticators-oidc-provider.md`; *revised 2026-12-03*, before which it was Auth0, the work on RAPD 2's branches). The token gives only who the person is; groups and roles come from rapd3's fed records. On a personal system there is one local user and no sign-in. The maintainer asked that this be built to bend for other sites, so the way a person signs in is a setting of the installation and not built into the hub: the hub asks one small component "who is this request from?", and phase 1 ships two such components, one for any sign-in service that follows the OpenID Connect standard (Auth0 is one) and one for the single local user. Another site adds its own, including a password store if it wants one, without changing the hub. rapd3's user records and access rules are the same whichever is used.

### 3.2 Launching on dissimilar hardware (goal 2)

This is the hub-and-worker pool of D 6.4, built as designed, with specialisation made explicit.

*Revised 2026-12-02 (`docs/adr/0006-workers-take-named-pipelines-and-are-chosen-by-rank.md`).* Workers take named pipelines; kinds and labels are gone.

- **Joining.** A staff member runs `rapd3 pool add-worker <name>` (or uses the pool page). The hub creates the worker's Redis user with its access rules and an upload credential, and prints a join token that works once and expires after 24 hours. On the machine, after `pip install`, `rapd3 worker join <hub-url> <token>` with the worker's settings exchanges the token for the credentials over HTTPS and keeps them, with the settings, in a file only that user can read. From then on `rapd3 worker start <name>`, or the systemd unit it writes, needs nothing else. `rapd3 pool remove-worker <name>` revokes both credentials; a job it held becomes lost. No central file is edited. On a single machine there is no Redis and `rapd3 worker` simply starts.
- **Workers and machines.** A worker runs one job at a time. A machine may run several workers, each with its own name and credentials and given its share with `--cores N` and, optionally, a GPU index, which it passes to its pipelines. By default one worker uses the whole machine.
- **What a worker says about itself.** The *pipelines* it takes (`--takes mxi-reduce,dimple-refine`; names only, no questions or patterns, so installing a new pipeline package does not put a machine in line for its jobs). What it *has*, found by probes: programs with versions and paths, cores, memory, a GPU. The *storage locations* it reads and where it mounts each (`--storage beamline=/mnt/beamline`). Its *rank* (`--rank N`, default 5; lower is preferred) and its *minimum priority* (`--min-priority person`, default none). With no `--takes` it takes every pipeline it has the programs for, and with no `--storage` it reads one location named `local` with paths as they are, which is right for a laptop. A pipeline it was told to take but cannot run is reported with what is missing; the worker still starts.
- **Which workers qualify for a job.** All of: the job's pipeline is one the worker takes and is not paused for it; the worker has the pipeline's programs at or above any minimum version the site sets for that pipeline, and a GPU if needed; it reads the storage location of the job's dataset; and the job's priority is at or above the worker's minimum. Earlier jobs' files come over HTTP and never limit where a job runs.
- **Choosing among them.** The best rank, then the worker idle longest. A job at or above a site-set priority that finds no idle worker of the best rank waits up to a hold time set per pipeline (for example 20 s for `mxi-reduce`) before going to a worse-ranked one; lower priorities go to any qualifying worker at once. So a standard job waits seconds for the GPU server instead of taking minutes on a CPU server, and a GPU server started with `--min-priority person` never fills up with background work. No running job is stopped to make room. The hub records each worker's run times per pipeline, and the pool page shows them beside the ranks. *Added 2026-12-05 (decision 24):* `rapd3 worker benchmark` measures a machine on the fast reference set before or after it joins; among workers of equal rank, the one with the faster benchmark for that pipeline is preferred, so with the default rank the benchmark decides and an explicit `--rank` still wins.
- **Assigning (revised 2026-12-02).** An idle worker says so with a `worker.ready` message carrying the above. Whenever a worker becomes idle, a job is queued or a hold runs out, the hub takes waiting jobs in priority order and offers each to the best qualifying idle worker on that worker's own Redis stream, where the worker, already waiting, receives it within milliseconds. The hub records the claim in its store; the stream entry stays pending until the worker has sent the job's last message. The messages are specified in `rapd3-redis-signalling.md`. *Before 2026-12-02* workers pulled jobs from a stream for each kind and label (ADR 0003, since amended).
- **A job nothing can run.** It stays queued and the hub records why: workers that take it are busy, or no worker in the pool takes it, with what is missing (the pipeline, a program, a version below the minimum, a GPU, the storage location). The reason is on the job's page and goes out as a `job.waiting` event. It is not failed for this, because a machine may join, except at its deadline or after a site's limit (for example 24 hours).
- **Changing a running worker.** From the hub (pool page or `rapd3 pool set`), effective from the next offer and recorded with who and when: rank, minimum priority, pipelines paused for that worker, and drain (finish the current job, take no more until resumed). What the machine can do, its pipelines, storage and share of the machine, is changed only on the machine with a restart, so the hub can narrow what a worker takes but never widen it. The pool page shows a worker's own settings and any change made from the hub.
- **Program versions.** The hub keeps a register of each worker's programs, versions, paths and when they were probed, with history. A worker probes again at start, every hour while idle and on `rapd3 worker reprobe`, and a change goes in its next `worker.ready`. A versions page and `rapd3 pool versions` show programs against workers, each marked below the pipeline's minimum, behind the newest in the pool, or current, grouped by host since one install fixes every worker on it. A change, or a worker below a minimum, raises a `pool.versions_changed` event for staff.
- **When things go wrong.** A worker renews a heartbeat key in Redis every few seconds. If it lapses, the hub marks the job *lost* and queues it once more or fails it with the reason shown. A retry goes first to qualifying workers on another host, and back to the same host only if no other can take it; a host that loses several jobs in a day is flagged on the pool page. Every job is always in exactly one stated condition (queued, running, succeeded, negative, failed, lost, cancelled: D 5.1). RAPD 2 has no such record, and 4 to 7% of its integrations were started and never finished (R 6.3).
- **Storage.** In phase 1 every worker reads the image files in place, and there is one storage location. To keep phase 3 open (section 7), a dataset's whereabouts is a named storage location plus a path, not a bare path, and the storage location is one of the conditions above. The result summary returns as a Redis message; the small output files are uploaded to the hub over HTTP, so a worker never needs to write to the hub's disk. *Decided 2026-12-05 (decision 27), so that the phase 3 storage can be anything:*
  - A storage location has a **kind**. Phase 1 builds only `posix`, a mounted directory; an object store (`s3`) can be added as a new kind with its own reader, with no change to the dataset, job or result shapes. A dataset is a location plus a **key** within it.
  - A dataset may be recorded in **more than one location**, with checksums, so that a copy made later is the same dataset and a job can go to any worker that reads either copy.
  - **Only the worker knows the kind.** It turns a dataset into local files in its scratch area before the program starts, so wrappers and pipelines always get local paths.
- **How a worker connects.** Exactly two outbound connections and nothing inbound: Redis over TLS, as its own user limited to its own streams and keys, and the hub's HTTPS interface for files. A machine behind a firewall that allows outbound connections can therefore join, wherever it is.
- **Files between jobs (added 2026-11-30).** A job's outputs are of two sizes. Small ones (the merged reflection file, logs, the summary's plots) are uploaded to the hub. Large ones (integrated reflections, unmerged data) stay in the job's work directory, which is on a named storage location and recorded with path and checksum. A worker fetches a job's inputs from the hub over HTTP before it starts: for DIMPLE, the merged file from the mxi job and the model from the project's files. So a `fit-ligand` machine needs no access to a `reduce` machine's disk.

### 3.3 The first chain: mxi, then DIMPLE (goal 3)

**What happens.** Something tells the hub that an NXmx dataset is complete and should be processed: `rapd3 process <master file>` on the command line, or at NE-CAT a small sender in the site package that hears it from the beamline. The hub does not watch the beamline or the disk itself; it waits for that signal (decided 2026-11-29). The hub queues an mxi job. When that succeeds, and the dataset's project has a reference model and its structure-solution switch is on (the Authenticator's `structureSolutionToggle`), the hub queues a DIMPLE job with the merged data and the model. Nobody asks for either. Both can also be started by hand with chosen settings, which covers re-integration on request at no extra cost.

**What the targets mean (decided 2026-11-30).** Two targets, measured from the dataset being announced complete:

1. **The mxi result within 30 seconds.** This is the answer the collection software and the people at the beamline wait for.
2. **A full DIMPLE run, as fast as possible.** DIMPLE runs with its normal refinement, not a cut-down first pass. It has no fixed number; M0 gives the starting time, and the work of section 3.5 is to bring it down.

Both are aims. Every run reports its times against them, but phase 1 is not held open until they are met. This replaces the earlier "under 60 seconds for the whole chain, 30 if possible".

**Where the time goes, on the figures available.**

| Stage | What is known | Source |
|---|---|---|
| Announcement and start of the mxi job | Under 2 seconds by design | Section 3.2 |
| mxi, images to scaled data, 3,600 frames of an Eiger 16M | 36.6 s on a laptop with a GPU; 59 s on another laptop | mxi's own documents, as recorded in R 5.3.6 |
| mxi integration step alone, 3,600 frames | 27 s on a two-socket server with a GPU | The same |
| mxi on a dense dataset | 183 to 292 s | The same |
| Merging to the file DIMPLE reads | Not measured | — |
| DIMPLE | About 3 minutes, 3 to 10 with molecular replacement. Diamond's median from end of collection to a DIMPLE map is 352 s | R 5.3.6 |
| DIMPLE and mxi in RAPD 2 | RAPD 2 records each run's time (`record_run_time`, `src/pipelines/dimple/pipeline.py:337`, `:372`; `src/pipelines/mxi/pipeline.py:644`), but only for results since that change was deployed (commit `5d9a9a58`, 2026-10-31) | RAPD 2 |

Inference: on these figures mxi's integration step alone takes about 27 seconds on a server with a GPU, so 30 seconds for the mxi result needs that machine, everything else out of the timed path, and a dataset no larger than 3,600 frames; it is not ruled out. DIMPLE at about 3 minutes is then most of the time to a map, which is why it is a separate target. M0 measures both on NE-CAT's data and machines.

**What can be done to reach it.** These are the means available; M0 shows which are needed.

- Give mxi the machine it is fastest on. Its GPU path covers spot finding and profile fitting (R 5.3.7).
- Take everything that nobody is waiting for out of the timed path. RAPD 2's mxi pipeline writes an HTML report and builds an archive before it finishes (`src/pipelines/mxi/pipeline.py:447`, `:829`). In rapd3 the result is sent first and those follow.
- Run the full DIMPLE fast rather than run less of it. RAPD 2 calls it with its defaults, which are 10 cycles of rigid-body refinement, 4 of jelly-body and 8 of restrained refinement, a search for unmodelled density, and molecular replacement when the first R factor is above 0.4 (`src/plugins/ccp4_common.py:1174-1214`). Those stay (decided 2026-11-30); the means are a fast machine, all its cores, and skipping molecular replacement only where DIMPLE itself decides it is not needed.
- Prepare DIMPLE's inputs while mxi runs: fetch and check the model, and have the free-R flags ready.
- Work on fast local disk and copy results out afterwards.
- Keep the DIMPLE job on a machine that is already free, so it never waits behind another integration.
- Start DIMPLE the moment mxi's merged file exists; the planner does not wait for anything else.

**What DIMPLE needs.** CCP4 on the worker: RAPD 2's pipeline checks for `dimple`, `pointless`, `refmac5`, `phaser`, `molrep`, `rwcontents`, `cad`, `unique` and `freerflag` (`src/pipelines/dimple/pipeline.py:381`). So a machine that takes DIMPLE jobs is one where the site has installed CCP4. A machine that only takes mxi jobs needs only Python and mxi.

**One gap to close.** DIMPLE reads merged data. RAPD 2's mxi pipeline stops at scaled, unmerged intensities and its merging step is switched off (`src/pipelines/mxi/README.md`). RAPD 2's disabled route was `dials.merge` (its call is commented out at `src/pipelines/mxi/pipeline.py:453`), so nothing carries over. mxi has a `merge` subcommand (R 5.3.7). Whether its output is accepted by DIMPLE as it stands, or needs a CCP4 step in between, is not verified and is settled first in M0.

### 3.4 Broadcast (goal 4)

**What is sent.** An *event* for each thing that happens to a job: queued; taken by a machine; each step started and finished, with what that step found (after indexing, the cell; after scaling, the statistics); the final result; or the failure and its reason. What a step found is a partial summary in the question's own model, so a running job is shown with the same renderer as a finished one (decided 2026-12-02, `rapd3-result-summary.md` section 6). Events are kept in order in the hub's store and also written to a Redis stream, so a consumer that connects late or reconnects can ask for everything after the last one it saw.

**Who receives it, and how.**

| Consumer | How it receives events |
|---|---|
| The web page | A standing HTTP connection from the browser (Server-Sent Events: D 5.3). Each event is checked against the person's groups before it is sent |
| The command line and scripts | The same connection: `rapd3 watch` prints events as they arrive |
| AI agents | Through the agent package, which reads the same feed |
| Systems that display results, such as NE-CAT's remote system | Events for what is happening, and the shared record for what is done, which holds enough to show a result without rapd3's page (decided 2026-11-29). *Decided 2026-12-05 (decision 25; `docs/adr/0013-outside-systems-read-rapd3s-published-outputs.md`):* at NE-CAT, remote follows the `events` stream through its own consumer group and reads the shared record for its result cards, and necat-stats reads the shared record. They receive rapd3's results from M6 |
| rapd3's own processes, and other systems | The Redis `events` stream, read through a consumer group with a read-only user. A *publisher* in a site package reshapes events only for a system that cannot read the stream; phase 1 has none, and nothing is written in RAPD 2's channels or shapes (decision 25) |

**The shared record (decided 2026-11-29).** Besides its private store, the hub writes each session, dataset, result and its records of projects and samples to a permanent database that other systems may read and only rapd3 writes. At NE-CAT that is MongoDB. Every record carries its kind and a version number for its shape, so a consumer can read the shapes it knows and move to a new one when it is ready. Ids are rapd3's MongoDB-style object ids, the same in every system that keeps them. The full description is in D 5.3. In phase 1 this covers what phase 1 produces: sessions, datasets, mxi and DIMPLE results, projects and samples; users, groups and memberships (decision 8); and the ledger (ADR 0007).

**Results in users' directories (decided 2026-11-30).** RAPD 2 copies each result's archive files into the user's process directory and adds their checksums to `SHA1SUMS` there (`src/sites/site_adapters/necat_remote.py`). rapd3 keeps this at NE-CAT through a *copier* in `rapd3-necat`: a small program that reads the `events` stream and copies each finished result's files, with checksums. It is the only rapd3 process with write access to users' file space. It is built in M4 and stays switched off, by a site setting, until M6 (decision 25).

A pipeline reports progress through the shared runner with one call, so no pipeline knows who is listening. The worker sends those events to the hub through Redis, and the hub records them before passing them on. This replaces RAPD 2's arrangement, in which each compute node pushes its result onto a Redis list that nothing tracks (D 3.3).

### 3.5 Wrappers and pipelines built from RAPD 2's code (goal 5)

**Two layers (decided 2026-11-29).** Each crystallography program rapd3 uses has one *wrapper*, and *pipelines* use the wrappers. D 5.2 has the full description; in short:

- A **wrapper** knows one program: its command line, the input files it wants, how to read its output into plain values, how to ask its version, and the ways it fails. It starts the program only through the shared runner, which records the command, the times and the version. It knows nothing about jobs, the hub or the six questions, so it can be called and tested on its own.
- A **pipeline** answers one question. It declares its inputs, calls wrappers in order, makes the choices between steps, and returns the common result for its question. The programs it needs are the ones its wrappers declare, so they are stated once.

RAPD 2 has the same two words: a plugin "wraps a single external program" and a pipeline "coordinates a series of actions" (RAPD 2's `CLAUDE.md`). It does not hold to the split. Its mxi pipeline builds and runs the `mxi` commands itself and has no plugin (`src/pipelines/mxi/pipeline.py:262`, `:270`, `:332`), and DIMPLE's runner and parsers sit in `src/plugins/ccp4_common.py` (1,369 lines, 22 functions) beside unrelated CCP4 helpers. In rapd3 the rule is strict: only a wrapper starts a program.

**The method.** Start from the RAPD 2 pipeline and plugin. Keep what they know about the program: the order of steps, the settings that work, the checks, the known failures and what to do about each. Move what concerns one program into its wrapper and what concerns the question into the pipeline. Remove what ties either to RAPD 2's platform: the process and handler classes, the site file, the cluster adapter, the Redis and MongoDB calls.

**For phase 1.**

| Piece | Kind | Built from | Size of the starting point |
|---|---|---|---|
| `mxi` | Wrapper | The command building and output reading in `src/pipelines/mxi/pipeline.py` | Part of 940 lines |
| `mxi-reduce` | Pipeline, question `reduce` | The step order and checks in the same file | Part of 940 lines |
| `dimple` | Wrapper | `run_dimple` and the `parse_*` functions in `src/plugins/ccp4_common.py` | Part of 1,369 lines |
| `dimple-refine` | Pipeline, question `fit-ligand` | `src/pipelines/dimple/pipeline.py` | 722 lines |

A wrapper's tests use output recorded from real runs, so most of them need neither data nor the program installed. Only the reference-dataset tests below need both.

**What "robust" means here, as things to build and test.**

- What the runner records about a command never includes a secret: settings marked secret are replaced before the command, its environment or its output are stored. RAPD 2 has leaked database passwords into pipeline logs this way.
- Every outside program runs under a time limit, with its exit status, output and duration recorded. A time-out is a stated failure, not a job that never ends.
- A failure names the step and the reason in fixed words (for example "indexing: too few spots"), so failures can be counted and a consumer can act on them.
- Results are read from what the program writes for machines, not from its printed tables. RAPD 2's mxi pipeline reads RMSDs and the resolution limit out of log text (`src/pipelines/mxi/pipeline.py:540-552`, `:616`), which breaks when the wording changes. mxi keeps the same figures in its output file (R 5.3.7).
- Inputs are checked before a machine is committed: the file is complete and readable, the model exists and is a model.
- A set of reference datasets with known answers runs in continuous integration for every change. RAPD 2 does this on NE-CAT's own runners through its GitLab project. *Decided 2026-12-04 (section 8.1, decision 22; `docs/adr/0011-real-data-tests-on-a-self-hosted-runner.md`):* the tests that need real data and real programs run on a GitHub self-hosted runner at NE-CAT, on a GPU machine of the production mxi worker's class, in a fresh container per job from a private image holding the programs. They run on pushes to the repository, in the merge queue and by hand, never on a fork's pull request. A fast set of cut-down datasets must pass in the merge queue; the full set runs nightly and before each release and opens a `data-regression` issue when it fails. The datasets are public NXmx data with deposited structures and a few NE-CAT staff datasets on test crystals, never users' data, listed in a manifest with their checksums. Tests that need neither data nor programs run on GitHub's own machines.
- The failure tests of D 6.4 are run on purpose: stop the worker, cut its network, restart the hub mid-job, restart Redis mid-job, cancel mid-job.

**What "fast" means here.** The time of every step is recorded with every result, so the slow step is always known. Only the timed path runs before the result is sent. Thread counts and the GPU setting come from what the worker found on its machine, not from a site file.

---

## 4. What phase 1 leaves out

Each of these is in the requirements for the first release or for cut-over and is not in the phase 1 goals.

- Snapshots: indexing and strategy.
- Decisions returned to the collection software with a dependable response time. Phase 1 broadcasts results; it does not yet issue verdicts with deadlines.
- The after-run checks (twinning, anomalous signal, radiation damage, the unit-cell lookup).
- Dataset groups and joining many small datasets.
- A second integration pipeline. That is phase 3 (section 7).
- Molecular replacement beyond what DIMPLE does itself.
- Search across sessions, bundles for download, image display, comparison side by side.
- RAPD 2's old results, which stay in RAPD 2's database and are never imported (decided 2026-12-02, section 8.1).

---

## 5. Order of work

Each milestone ends in something that can be shown. Weeks are person-weeks and are my inference (section 6).

**M0. Prove the chain and the inputs (3 to 4 weeks, before or at the start of M1; reordered 2026-11-30, item (e) added 2026-12-01).** Five things, none of which needs the hub:

- **(a) The chain by script.** A plain script runs mxi, then `mxi merge`, then a full DIMPLE on NE-CAT's own NXmx data at three sizes and one dense case, on candidate machines, with and without the GPU. The script is written as the first version of `rapd3 worker benchmark` (decision 24), so the tool that answers the 30-second question is the one NE-CAT later uses to measure machines. It settles whether `mxi merge` output goes straight into DIMPLE, and gives the time of each step against the 30-second mxi target and the DIMPLE starting time. RAPD 2's recorded times since 2026-10-31 are the comparison.
- **(b) The completion signal.** NE-CAT states what marks an NXmx dataset as complete at each beamline, and when each beamline writes NXmx (D 9.1, questions 8 and 9). *Added 2026-12-05:* a check of whether Labelit, Mosflm and BEST read NE-CAT's NXmx snapshot files, a few hours that tell phase 2 what it starts from.
- **(c) A read-only sender prototype.** It follows the beamline's Redis streams under its own consumer group and logs the signals it would send, with RAPD 2 undisturbed. This confirms that a second consumer group sees every entry (D 8.2).
- **(d) The machines.** NE-CAT has benchmarked candidate machines and added at least one GPU machine taking `mxi-reduce` and one CCP4 machine taking `dimple-refine` to the pool, so that M3's speed work is done on them. *Revised 2026-12-05:* NE-CAT chooses its hardware; the plan names none (decision 24).
- **(e) xia2.multiplex from mxi's reductions.** For two or three multi-crystal groups, each member is reduced once with mxi and once with xia2 using DIALS, and xia2.multiplex is run on each set. It first settles whether mxi's unmerged output can be converted to something xia2.multiplex reads, and with what. Then it compares the two merges: which members are kept, the clusters, CC½, completeness, multiplicity and resolution, and, for a group whose project has a model, DIMPLE's R-free and map. It also gives the time of each route. NE-CAT's own groups are used if they exist in NXmx; otherwise a published multi-crystal dataset in NXmx. This settles the rest of proposal P3 of `rapd3-phase1-components.md` section 5.1, whose format half ADR 0008 decided: if the mxi route merges as well, a group needs no second reduction of every run. It is the one item of M0 not on phase 1's path, so it may finish after M1 starts.

*Done when* there is a table of where the time goes for each size of dataset on the chosen machines, the merge question has an answer, the completion signal is written down, the prototype has logged a week of signals that match what was collected, and the two xia2.multiplex routes are compared in a table.

**M1. One machine, one dataset, live (18 to 25 weeks).** The records for a dataset, a job, a result and an event. The result contract: the `reduce/1` and `fit-ligand/1` summaries, file roles with their hand-over checks, display blocks, record hashes, the ledger and `rapd3 verify` (`rapd3-result-summary.md`). The shared runner. The `mxi` wrapper and the `mxi-reduce` pipeline. The hub with its store and queue. The message layer with its local back end, so no Redis is needed. A worker on the same machine. The command line. The event feed. Where a job's large and small outputs go (section 3.2). A page that lists datasets and shows a reduction as it progresses. Running the hub as a service: installation, schema migrations for its store, logs. *Done when*, on a machine with only Python, `pip install rapd3 rapd3-pipelines mxi`, one command to start and one command naming an NXmx file show the steps arriving live and then the result with its statistics and its record of what was run, and `rapd3 verify` checks that result back to the data.

**M2. People and samples (5 to 9 weeks).** Users, groups, sessions, projects, samples and project files, with create and edit on the page and the command line, history, and access by group. The feed operation and the NE-CAT adapter, steps 1 to 4 of `rapd3-people-and-samples.md` section 4.5. A dataset linked to its sample and project. Sign-in through the Authenticator's OpenID Connect provider, behind TLS. *Before it starts:* the Authenticator's `oauth` branch is merged and deployed and a rapd3 client is registered with it (section 9); and a read-only `rapd3_feed` user exists on the `remote` database, because a person can sign in only once their user record has been fed. *Revised 2026-12-03:* before, M2 waited for the Auth0 work in RAPD 2 and for the choice of how the adapter reads (now decision 19). *Done when* a project made by hand in rapd3 and a project fed from NE-CAT each appear with their samples, a reference model can be attached to either, a person fed from NE-CAT can sign in, and a person outside the group cannot see them.

**M3. The chain (4 to 6 weeks).** The `dimple` wrapper and the `dimple-refine` pipeline. The rule that starts it. A DIMPLE worker fetching its inputs from the hub (section 3.2). The page for its result. The timed path measured end to end on the machines chosen in M0. *Done when* `rapd3 process` naming an NXmx file and a sample in a project that has a model produces an mxi result and then a DIMPLE result with nobody asking, and both times are reported against their targets for each run.

**M4. The pool, NE-CAT's systems and the shared record (12 to 20 weeks; 13 to 22 before the publisher moved to M6).** Several machines, which brings the Redis back end of the message layer, a Redis user for each process with access rules, and TLS. Workers that take named pipelines, ranks, holds, minimum priorities, what a machine has and the versions register (ADR 0006). Lost jobs and the failure tests. The page that shows every machine and what it is doing. The NE-CAT sender, grown from M0's prototype, including NE-CAT's rule for finding a session from a directory. The copier to users' directories, switched off until M6. Each dataset keeps the beamline's identifiers from the signal (beamline, storage location, master file path, run number, puck, sample, position, source ids), with session and master path indexed in the shared record so that remote can match a result to the run it shows. The shared record in MongoDB, with the published shapes of its records, users, groups and memberships included, and the ledger's head published as an event (ADR 0007). Steps 5 and 6 of `rapd3-people-and-samples.md` section 4.5. Running all of it at NE-CAT: credentials for every process, supervision, monitoring, Redis persistence, and backups of the shared record with a tested restore. *Done when* a worker started to take `mxi-reduce` takes only mxi jobs, and a standard job waits for the best-ranked worker rather than going to a slower one; stopping a worker mid-job produces a lost job that is run again elsewhere; a run from the beamline lands on the right session, sample and project; an outside program receives the events for a run; a finished result's files appear, in a test directory, with checksums; an outside program with read-only access can show a finished result from the shared record alone; and the hub's store, deleted, is rebuilt from the shared record.

**M5. On real data beside RAPD 2 (7 to 9 weeks).** rapd3 processes NE-CAT's datasets as they are collected, on its own machines, visible to staff only, with RAPD 2 untouched (D 8.2). A report compares each mxi result with RAPD 2's result for the same data, and gives the distribution of both times. Faults found are fixed. A runbook for NE-CAT's staff. *Before it starts:* M2, M3 and M4 are done, and the beamlines write NXmx that both RAPD 2 and rapd3 can read. *Done when* every dataset collected during one week of beamtime has a job in a final condition, with counts by outcome; at least 20 of those datasets belong to projects with a model and have a DIMPLE result; and both times are known at the median and at the slowest tenth.

**M6. Broadcast to NE-CAT's systems (phase 1b; 1 to 2 weeks of rapd3's work; added 2026-12-05).** rapd3's results reach the people using NE-CAT's systems. remote's backend follows the `events` stream through its own consumer group with a read-only Redis user, taking `job.step` and `job.finished`, and sends each event only to the clients of its session; remote's page shows rapd3's mxi and DIMPLE results beside RAPD 2's, labelled by system, from new cards that read `reduce/1` and `fit-ligand/1` from the shared record. necat-stats reads the shared record nightly. The copier is switched on, so users get rapd3's files. rapd3's part: a consumer guide to the events, the summary models and the shared record's shapes, the read-only users, a reference consumer in `sites/necat/`, and help to remote's developers. remote's and necat-stats's changes are their own work and are not counted here. *Before it starts:* M5's comparison shows mxi's results fit to show users. *Done when* a user in a session sees rapd3's mxi and DIMPLE results appear live in remote, and on reopening the session; another group's user does not; necat-stats counts rapd3's runs; and the user's directory holds rapd3's files with checksums.

M2 and M4 depend on M1 and not on each other, so a second person could take one of them. M3 needs M2, because DIMPLE's model comes from the project; until then the model can be named on the command line. M5 needs everything before it, and M6 needs M5.

---

## 6. Effort

**This is my inference.** It uses the same basis as D 8.3: the size of the RAPD 2 code each part starts from, and that note's figures for the platform parts, reduced to what phase 1 needs. *Revised 2026-11-30* after a review found that the milestone figures were the table re-sliced without a mapping, and that several rows were lighter than D 8.3's. The table now shows where each row's weeks fall.

| Work | M0 | M1 | M2 | M3 | M4 | M5 | M6 | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Proving the chain, completion signal, sender prototype, first machines benchmarked | 2–3 | | | | | | | 2–3 |
| xia2.multiplex from mxi's reductions compared with DIALS's (decides P3) | 1 | | | | | | | 1 |
| Records and their interface: dataset, job, result, event | | 2–3 | | | | | | 2–3 |
| Hub: store, queue, events, HTTP interface, local message back end; then leases at pool scale and the Redis back end | | 3–4 | | | 2–3 | | | 5–7 |
| Worker and shared runner, `rapd3 worker benchmark`; then the failure tests | | 3–4 | | | 1–2 | | | 4–6 |
| Command line, one-command start, NXmx header reading | | 2–3 | | | | | | 2–3 |
| `mxi` wrapper and `mxi-reduce` pipeline | | 2–3 | | | | | | 2–3 |
| Files between jobs: where outputs go, fetching inputs | | 1 | | 0–1 | | | | 1–2 |
| Result contract: summary models, file roles and their checks, display blocks, record hashes, ledger, `rapd3 verify`; then publishing the ledger's head | | 2–3 | | | 0–1 | | | 2–4 |
| `dimple` wrapper and `dimple-refine` pipeline, the rule that starts it, its result page | | | | 3–4 | | | | 3–4 |
| People and samples: records, create and edit, history, access, sign-in, feed and adapter | | | 4–6 | | | | | 4–6 |
| Broadcast to NE-CAT's systems: consumer guide, read-only users, reference consumer, help to remote | | | | | | | 1–2 | 1–2 |
| Copier to users' directories | | | | | 1–2 | | | 1–2 |
| Shared record: MongoDB writer, versioned shapes, published schemas, retry queue, users and memberships | | | | | 3–5 | | | 3–5 |
| Web page for phase 1 | | 2–3 | 1–2 | 1 | 1 | | | 5–7 |
| NE-CAT sender, from the prototype | | | | | 3–4 | | | 3–4 |
| Deploying and running at NE-CAT: services, migrations, logs, TLS, credentials, supervision, monitoring, backups, runbook | | 1 | 0–1 | | 1–2 | 1 | | 3–5 |
| Running beside RAPD 2, comparison, speed work, fixes | | | | | | 6–8 | | 6–8 |
| **Total** | **3–4** | **18–25** | **5–9** | **4–6** | **12–20** | **7–9** | **1–2** | **50–75** |

That is about 11.5 to 17.5 person-months. Against the version of 2026-11-28 (37 to 54 weeks), the new rows are deploying and running (3 to 5), files between jobs (1 to 2) and the copier (1 to 2); M0 grew by a week; and the DIMPLE row, the sender and running beside RAPD 2 were raised to D 8.3's figures. On 2026-12-01 M0 gained a week for the xia2.multiplex comparison. On 2026-12-02 the result contract became its own row (2 to 4), with the hash-linked ledger the maintainer asked for. On 2026-12-05 the worker row gained up to a week for the benchmark command; most of it is M0's script. The same day the publisher row (1 to 2) moved from M4 to the new M6 as the work of letting NE-CAT's systems read rapd3's outputs, so the total is unchanged. The rows most likely to be wrong are the web page, which is the least defined, and running beside RAPD 2, which is where the unforeseen appears. Not counted: any change to the Authenticator or the collection software, and the beamlines' move to NXmx. As D 8.3 notes, the FastEP pipeline took from March to October 2026 beside other duties, so part-time work stretches these figures several times over.

---

## 7. After phase 1

Outlines only. Each needs its own plan when it is next.

**Phase 2: snapshots (decided 2026-12-05, decision 26).** The `characterise` question: from one snapshot or a pair, the lattice, likely symmetry, mosaicity, resolution, dose and a collection strategy, normal and anomalous; or a negative answer, which is the commonest answer today (R 6.3). It comes first because snapshots are most of RAPD 2's work and RAPD 2 cannot be retired at NE-CAT without them, and because phase 1 has built what they need: the hub and pool, priority and rank, the sender, the result contract, the broadcast path and the reference-set CI. It is mostly a new pipeline and its question, built from RAPD 2's `index` pipeline (section 3.5). It ends with RAPD 2 retired for snapshots. Its opening questions, for its own M0:

- Which strategy program reads NE-CAT's NXmx snapshots: Labelit, Mosflm and BEST as RAPD 2 uses them, or another. Phase 1's M0 checks whether the first three read the files (section 5, item (b)).
- How the answer is kept under 30 seconds dependably: today 61% of solved snapshots arrive within 30 seconds (R 6.3).
- How "could not index" is answered as a negative, with the spot-finding figures that say whether the image had diffraction at all.
- What the collection software receives, including what replaces the old remote's pre-filling of the run dialog from the strategy (ADR 0013).

**Phase 3, data moved to on-site storage outside the local network, for several integration pipelines** (phase 2 before 2026-12-05, and called "the second goal" in earlier text). After the standard result, a dataset is copied to the other storage, and workers that can read that storage run further integration pipelines on it: the XDS-based reduction, xia2, DIALS and autoPROC, each built from its RAPD 2 pipeline in the way of section 3.5. Their results return to the hub like any other. *Decided 2026-12-05 (decision 27):* NE-CAT chooses the storage when this phase is planned. Its workers connect as any other, so the one requirement on NE-CAT's network is that machines beside that storage can open TLS connections to the hub's Redis and HTTPS; if that cannot be allowed, a relay at the boundary forwards them, and no second worker protocol is built. This phase adds the storage's kind (an `s3` reader if it is object storage, rebuilding HDF5 as `eiger-minio-hdf5` does), the copy-out step that records the dataset's second location, and its workers. What phase 1 does to make this possible is in section 3.2: storage locations with names, workers that say which they can read, result summaries returned through Redis and files over HTTP. What is not yet known is what the storage is and how data gets there; NE-CAT answers that when this phase is planned (decision 27). For context, two NE-CAT prototypes write the detector's stream into MinIO object storage and turn it back into HDF5 (the `eiger-stream2-minio` and `eiger-minio-hdf5` repositories, read on 2026-11-28); I have not assumed they are the route.

**Phase 4: choosing the best dataset or datasets.** With several reductions of each run, and several runs of each sample, one rule in the hub ranks them from the common summary (D 5.2) and marks what is carried forward. A person can overrule it. This is where dataset groups and joining many small datasets belong.

**Phase 5: structure determination and fragment screening.** Molecular replacement built from RAPD 2's `mr` pipeline, including predicted models; and campaigns of one protein with a ligand per crystal, where the group comes from the project (R 11, decision 6).

**Still to be placed:** decisions with deadlines for the collection software (likely with phase 2, since snapshots are where the collection software waits for an answer); the after-run checks; cut-over from RAPD 2.

---

## 8. Decisions

### 8.1 Decided

1. **The speed targets (revised 2026-11-30).** The mxi result within 30 seconds of a completed dataset being announced, then a full DIMPLE run as fast as possible, with DIMPLE's normal refinement. Both are aims, not conditions for finishing the phase (section 3.3). This replaces "under 60 seconds for the whole chain".
2. **Sign-in.** rapd3 stores no passwords in phase 1: at NE-CAT the Authenticator's OpenID Connect provider (revised 2026-12-03, decision 20; before, Auth0), one local user on a personal system. It is built so another site can use a different way of signing in (section 3.1).
3. **When the feed and a local edit disagree.** The feed keeps the fields it sends up to date; rapd3 edits the rest; records made in rapd3 are never touched by a feed.
4. **Where the code lives.** One public repository on GitHub, `APS-24ID/rapd3` (created 2026-11-28), holding the code, the UI and the documentation, published as several pip packages (D 5.0). The NE-CAT site package (`rapd3-necat`) lives in a private repository of its own, because it holds NE-CAT's configuration and other sites never install it. *Amended 2026-12-04 (decision 23):* `rapd3-necat` is public, under `sites/necat/` in this repository; only NE-CAT's configuration and anything derived from its production data are private. Tools from outside are found through Python entry points, so they can live in any repository. The three planning documents move into `docs/research/` in `APS-24ID/rapd3`.

5. **Outside display and the shared record (2026-11-29).** Outside systems such as remote display rapd3's results. The hub keeps a private store and writes a shared, permanent record, read-only to others, with a version number on every record and ids shared across systems. At NE-CAT, a new MongoDB database, not RAPD 2's (section 3.4; `docs/adr/0001-shared-record-beside-a-private-working-store.md`). *Amended 2026-12-02:* RAPD 2's results are not copied in (decision 18).

6. **Redis for messages between rapd3's processes (2026-11-30; replaces "no Redis in the core" of 2026-11-29).** Signals, jobs, claims, heartbeats, progress, results and events travel on Redis streams with consumer groups; the hub's store stays the record of every job. People reach the hub over HTTP. Reasons: NE-CAT already runs Redis; one messaging system everywhere; a single laptop must not need Redis, so one machine uses a local back end on SQLite with the same message operations, and a pool of machines uses Redis (`docs/adr/0003-redis-for-messages-between-rapd3-processes.md`).

7. **Deploying and running at NE-CAT is planned work (2026-11-30).** About 3 to 5 person-weeks, spread across M1 to M5 so that each milestone ends with what it built running at NE-CAT (sections 5 and 6).

8. **Users, groups and memberships are in the shared record (2026-11-30).** The shared record is then the one thing to back up, and the hub's store can be rebuilt from it. Outside readers do not see users and memberships unless a site grants it (ADR 0001 as amended; `rapd3-people-and-samples.md` section 4.4).

9. **Results are copied into users' directories at NE-CAT (2026-11-30).** By a copier in `rapd3-necat` that follows the event stream, built in M4 (section 3.4).

10. **M0 proves the chain before the hub is built (2026-11-30).** A scripted chain, the completion signal, a read-only sender prototype, and a GPU and a CCP4 machine benchmarked by NE-CAT and added to the pool (section 5; revised 2026-12-05, decision 24).

11. **Files between jobs (2026-11-30).** Small outputs are uploaded to the hub and large ones stay in the job's work directory on a named storage location; a worker fetches its inputs from the hub (section 3.2). This closes a gap the review found; it is my recommendation, worked in as part of folding the review.

12. **Planner rules are Python plugins (2026-12-01).** Found like pipelines; a rule proposes jobs and the hub creates them. Phase 1's rules, including the one that starts DIMPLE in M3, are written this way (`docs/adr/0004-planner-rules-are-python-plugins.md`).

13. **A group's combine jobs are limited by free machines (2026-12-01).** One waits per group and pipeline and takes in new members; as many run as there are suitable idle machines; earlier ones finish (`docs/adr/0005-group-combines-limited-by-free-machines.md`).
14. **Workers take named pipelines and are chosen by rank (2026-12-02).** No kinds or labels. A job qualifies for a worker by pipeline, programs and versions, storage location and minimum priority; rank chooses among them, and an urgent job holds briefly for a better-ranked worker. Several workers may share a machine. Workers join with a token from the hub, which keeps a register of program versions (section 3.2; `docs/adr/0006-workers-take-named-pipelines-and-are-chosen-by-rank.md`).
15. **What a result holds (2026-12-02).** Each question's summary is a versioned contract model, checked by the hub; phase 1 defines `reduce/1` and `fit-ligand/1` only. Statistics are named after mmCIF `reflns`; files are referenced by role; a running job sends a partial summary in the same model; display blocks are a fixed, versioned set used for presentation only. This decides P4 of `rapd3-phase1-components.md` (`rapd3-result-summary.md`).
16. **Results are hash-linked and entered in a ledger (2026-12-02).** Each result's record hash covers the record hashes of the results it was built on; the hub keeps an append-only, hash-chained ledger and publishes its head; corrections supersede, never edit; `rapd3 verify` checks a result back to the data. No distributed consensus (`docs/adr/0007-hash-linked-results-and-a-ledger.md`). *Amended 2026-12-05:* hashed content holds no personal data (who asked is an id; names and free text sit outside the hash), and each result also carries an input hash over what it was asked to do, for finding earlier results and spotting non-determinism.
17. **One hand-over format for each file role (2026-12-02).** MTZ for merged and unmerged data and map coefficients, mmCIF for models, text for logs, HTML for reports. The producing wrapper converts, only files that fill a role, and native files stay in the work directory (`docs/adr/0008-one-hand-over-format-per-file-role.md`).
18. **rapd3's results only (2026-12-02).** RAPD 2's results are not imported. RAPD 2's database is kept read-only after retirement with a small viewer, outside systems look an id up in both, and an old dataset can be processed again in rapd3 (`rapd3-result-summary.md` section 10; ADR 0001 as amended).
19. **How the NE-CAT adapter reads the Authenticator (2026-12-03; was 8.2 item 2).** Directly from the `remote` database, with a read-only role `rapd3_feed` granting `find` and `changeStream` on users, groups, sessions, projects, samples and pucks only, the password hashes stripped by the server and checked by a test. Change streams carry each change; a full comparison runs at start-up, when a resume token expires, and nightly; removed records are retired. A membership needs both sides to list it. rapd3 writes nothing back: remote finds rapd3's results in the shared record by project or sample id. A signal naming an unknown session or sample is processed at once, visible to staff only until the adapter fetches the record. The Authenticator issues `remote/authenticator#56` and `#57` record what was found on the way (`docs/adr/0009-necat-feed-reads-the-authenticators-database.md`; `rapd3-people-and-samples.md` section 4.2).
20. **Sign-in at NE-CAT through the Authenticator's OpenID Connect provider (2026-12-03).** Through rapd3's generic OIDC component, as a confidential client with authorization code and PKCE; Auth0 stays possible by configuration. Replaces Auth0 at NE-CAT (`docs/adr/0010-necat-sign-in-through-the-authenticators-oidc-provider.md`).
21. **Records in phase 1 (2026-12-03; was 8.2 item 6).** Users, groups, memberships, sessions, projects, project files and samples. No records of dewars, pucks or shipping; a sample copies its puck's name and position, and the adapter reads pucks only for that.
22. **Where the tests that need real data run (2026-12-04; was 8.2 item 7).** On a GitHub self-hosted runner at NE-CAT, limited to this repository, taking only pushes, the merge queue and manual runs, each job in a fresh container with no NE-CAT credentials. A fast set is required in the merge queue; the full set runs nightly and gates releases; an admin may merge past a runner outage, on record. The runner has its own GPU machine of the production mxi worker's class, sharing the M0 machine until a second exists and yielding to production jobs from M5 (section 3.5; `docs/adr/0011-real-data-tests-on-a-self-hosted-runner.md`).
23. **Site packages are public; site configuration is private (2026-12-04; amends decision 4).** `rapd3-necat` lives under `sites/necat/` in this repository, published as its own package, so other sites can see how a sender, feed adapter, copier and reference consumer are built. NE-CAT's site file, deployment notes and anything derived from production data live in a private `rapd3-necat-config` repository in NE-CAT's GitLab; credentials in `~/.config/rapd3/`. Test data for the site package is synthetic, and a check fails the build if a site's host or stream name appears in the repository (`docs/adr/0012-site-packages-public-site-configuration-private.md`).
24. **NE-CAT chooses the machines; rapd3 measures them (2026-12-05; was 8.2 item 1).** NE-CAT tests candidate machines and adds the ones it picks to the pool, the data-test runner's machine included; the plan names none. rapd3 ships `rapd3 worker benchmark`, which runs each pipeline's timed path on the fast reference set three times and reports median step times, programs and versions, cores, memory, GPU and storage read speed, with no hub needed. A worker sends its benchmark with `worker.ready`; the hub keeps it and the pool page compares workers. Among workers of equal rank the faster benchmark is preferred; an explicit rank or a hub override still wins. A change of programs or GPU driver marks the benchmark out of date. M0's scripted chain is the benchmark's first version (ADR 0006 as amended).
25. **Who receives the broadcast, and how (2026-12-05; was 8.2 item 3).** In phase 1, as phase 1b in M6 after the trial beside RAPD 2: remote, live from the `events` stream and on demand from the shared record, showing rapd3's results beside RAPD 2's; necat-stats from the shared record; users' directories through the copier, built in M4 and switched on in M6. Not in phase 1: remote1_ui, the collection software, and notifications to people. Outside systems read rapd3's published outputs; nothing translates rapd3's results into RAPD 2's channels or collections. A dataset keeps the beamline's identifiers, and remote matches results to runs by session and master file path (`docs/adr/0013-outside-systems-read-rapd3s-published-outputs.md`).
26. **Snapshots are phase 2 (2026-12-05; was 8.2 item 4).** Straight after phase 1, before the storage-and-pipelines goal, which becomes phase 3; best-dataset selection and structure work become phases 4 and 5. Phase 2's opening questions (strategy program, the 30-second answer, the negative answer, what the collection software receives) are left to its own M0; phase 1's M0 checks whether Labelit, Mosflm and BEST read NE-CAT's NXmx snapshots (section 7).
27. **The phase 3 storage is NE-CAT's choice; phase 1 leaves the door open (2026-12-05; was 8.2 item 5).** Storage locations have a kind (only `posix` built), datasets are a location plus a key and may be in several locations, only the worker knows the kind, and a worker needs only two outbound TLS connections, to Redis and to the hub's HTTPS. Phase 1 builds no `s3` kind, copy-out or phase 3 worker, and the estimate is unchanged (sections 3.2 and 7).

### 8.2 Still open

Each has a recommendation. M1 can start without any of them; the milestone that needs each answer is named.

1. ~~**Machines for mxi and DIMPLE.**~~ *Decided 2026-12-05* (section 8.1, decision 24): NE-CAT benchmarks machines and adds them to the pool. Originally: at least one GPU machine and one CCP4 machine, and the data-test runner's GPU machine of the same class (decision 22).
2. ~~**How the NE-CAT adapter reads the remote system.**~~ *Decided 2026-12-03:* directly from the database (section 8.1, decision 19).
3. ~~**Who must receive the broadcast in phase 1, and how they listen.**~~ *Decided 2026-12-05* (section 8.1, decision 25). Originally: The web page, command line and agents are covered, and remote is one of the outside systems that display results (section 8.1). Which other NE-CAT systems, and whether each reads the shared record, rapd3's Redis `events` stream directly, or what the site package's publisher writes for it, such as RAPD 2's pub/sub channels (section 8.1). *Needed for M4.*
4. ~~**Where snapshots fall.**~~ *Decided 2026-12-05* (section 8.1, decision 26). Originally: They are RAPD 2's most used function and no phase names them. Recommendation: straight after phase 1, before the second goal, because RAPD 2 cannot be retired without them. *Needed before phase 2 is planned.*
5. ~~**What the storage in phase 3 is ("the second goal").**~~ *Decided 2026-12-05* (section 8.1, decision 27): left to NE-CAT when phase 3 is planned; phase 1 leaves the door open. Originally: What it is, how data reaches it, and whether machines beside it can reach the hub and its Redis. *Needed only to confirm that section 3.2 leaves the door open.*
6. ~~**Records in phase 1.**~~ *Decided 2026-12-03* as proposed (section 8.1, decision 21).
7. ~~**Where the tests that need real data run.**~~ *Decided 2026-12-04* (section 8.1, decision 22).
8. **When each beamline writes NXmx, and what marks a dataset complete** (D 9.1, questions 8 and 9). Both systems must read the same files for M5's comparison. *Asked in M0; needed for M4 and before M5.*

---

## 9. Risks

- **The 30-second mxi result may not be reachable on real hardware.** mxi's integration step alone is about 27 seconds on a server with a GPU. The maintainer has set it as an aim, so this is a risk to how fast the answer is and not to finishing the phase. M0 shows early how far off it is, on the machines chosen for it.
- **The Authenticator's OpenID Connect provider is not merged.** It is on the Authenticator's `oauth` branch, which supports the authorization code flow, refresh tokens and public clients; rapd3 needs it deployed and a client registered, confidential if the provider accepts one. M2 waits for it, or signs in through Auth0 by configuration in the meantime. *Revised 2026-12-03;* before, this risk was RAPD 2's unmerged Auth0 branches, which rapd3 no longer needs.
- **One runner for the data tests.** If its machine fails, the merge queue waits for an admin override and the nightly set stops. A second runner of the same class, or the M0 machine registered as a standby, removes this; until then the outage rule of decision 22 applies.
- **The adapter depends on the Authenticator's schema.** Reading the database directly means a change to a collection's shape reaches the adapter without an interface in between. The adapter's mapping is tested against a copy of the `remote` database, unknown fields are logged and skipped, and the nightly comparison reports what it could not map.
- **NXmx at the beamlines.** M0 needs NE-CAT's own NXmx data and M5 needs both systems reading the same files. When each beamline changes over is not rapd3's to decide (section 8.2, item 8).
- **No NE-CAT project holds a model today.** In a copy of the Authenticator's records from 2026-11-11, none of 721 projects has a PDB code, sequence or cell (`rapd3-people-and-samples.md`, section 2.8). The DIMPLE chain needs one, so in phase 1 the model is a project file attached in rapd3 or is named with the job, and M5's DIMPLE results depend on staff or users attaching models.
- **mxi is new.** Its repository dates from 2 October 2026 and RAPD 2 has 19 production results from it (R 5.3.7). Phase 1 has no second integration pipeline to fall back on, because that is phase 3. Running beside RAPD 2 (M5) is the protection: RAPD 2's own result for the same data is the check on every mxi result.
- **Two systems holding the same people and samples.** Giving rapd3 its own records means they can disagree with NE-CAT's. The rule decided in section 8.1 and the recorded history are what contain this.
- **DIMPLE's inputs.** The step from mxi's output to what DIMPLE reads is unverified (section 3.3). M0 settles it first.
- **Work that belongs to others.** Whatever the collection software must do to announce datasets, the Authenticator must do for sign-in and the feed, and remote and necat-stats must do to read rapd3's outputs (M6, ADR 0013).
- **Phase 1 does not let RAPD 2 be switched off.** Both systems run until snapshots and the rest of section 4 exist.
