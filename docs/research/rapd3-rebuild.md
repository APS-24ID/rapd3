# rapd3: can it be rebuilt as a set of simpler projects, and how?

*Research note, 2026-11-27. Revised 2026-11-28 to answer to the requirements in `docs/research/rapd3-what-it-does.md`. Written against RAPD 2.2.0 on branch `328-auth0` (commit `d0112f1e`).*

*Since 2026-12-20 (ADR 0015):* rapd3 keeps its record in MongoDB, on a single machine too, and a separate outlet writes what NE-CAT's remote system reads (ADRs 0016, 0019). Where this note says SQLite store, PostgreSQL option or shared record, read that. SQLite remains only as the message layer on a single machine.

## How to read this document

Four kinds of statement appear below and they are kept apart.

- **Requirement** marks something the design must satisfy. Requirements are not argued here. They are cited from the requirements document as "R 3.2", meaning section 3.2 of `docs/research/rapd3-what-it-does.md`, or as "R 11, decision 5", meaning a decision recorded in its section 11. A source key in square brackets after an "R", such as R [MXI], resolves in that document's section 10.
- **Verified** statements carry a source. For RAPD 2 the source is the code, cited as `path:line`. For outside tools the source is the project's own documentation, repository, licence text or release metadata, cited as a URL. Those in sections 2 to 4, 6.2 and 6.5 were read on 2026-11-27. Those added in the revision were read on 2026-11-28 and say so.
- **Inference** marks my own reasoning from those sources. It can be wrong.
- **Recommendation** marks a proposal. The maintainer decides.

Two terms are used throughout. *Cut-over* means NE-CAT switching from RAPD 2 to rapd3. A *tool* is what RAPD 2 calls a pipeline: one folder of code that answers one question by running maintained programs (section 5.2).

Limits on the evidence:

- Outside pages for the first version were read through a fetch tool that summarises each page, so short quotations are as that tool reported them. I re-read six of the most load-bearing pages directly (PostgreSQL versions and `SKIP LOCKED`, the DECTRIS XDS page, Procrastinate, Chancy, PGQueuer heartbeats) and they matched.
- For the revision I read directly: the PyPI records of the libraries the core would depend on; SQLite's page on appropriate uses; MongoDB's page on its record identifier; the XDS parameter page; and parts of two of mxi's documents (`docs/output.md` and `docs/commands.md`). Everything else about outside tools in the new text is taken from the requirements document, with its source key.
- I did not run any pipeline, submit any job, or connect to any NE-CAT system. Everything about production behaviour is read from code, scripts and runbooks in the repository, or from the production counts in the requirements document (R 6.2, R 6.3).

Section 9 lists what could not be verified.

## What changed on 2026-11-30

The maintainer decided that Redis carries the messages between rapd3's own processes (ADR 0003, which supersedes ADR 0002; R 11.2 decision 19). Sections 1, 5.0, 5.3, 5.4, 5.11, 5.12 and 6.4 were edited to match:

- Signals from senders, record changes from a site's adapter, jobs, claims, heartbeats, progress, result summaries, cancels and the hub's events travel on Redis streams read through consumer groups, with expiring keys for heartbeats.
- The hub's store stays the record of every job, and the hub stays its only writer. Redis delivers; it is not the job record.
- People, the command line and agents still reach the hub over HTTP with sign-in, and the web page's live view stays Server-Sent Events. Result files are still uploaded over HTTP.
- On a single machine, such as a laptop, no Redis is needed. The core defines the message operations once (add to a stream, read through a group, acknowledge, list pending, claim stale entries, expiring keys) and has two back ends: Redis, and a local one that keeps the same streams in a SQLite file beside the hub's store, which only processes on that machine open. `rapd3` uses the local one unless a Redis address is set. A second machine joining the pool needs Redis. Ease-of-use target 1 (R 5.1) therefore still holds.
- The maintainer's reasons: NE-CAT already runs Redis; one messaging system everywhere; a single laptop must not need Redis.

## What changed on 2026-11-29

The maintainer read the requirements and decided five things (R 11.1, decisions 11 to 15). This note was edited to match:

- *The hub waits to be told.* It does not watch beamlines or disks. A separate program sends the signal that data are ready: the command line, or a sender in a site package. Section 5.5 is now "Signal and planner", and the NE-CAT watcher is the NE-CAT sender.
- *Processing during collection is out for now, not for good.* The signal is designed so that a "run in progress" signal could be added later without changing the core (section 5.5).
- *Wrappers and pipelines.* What this note called a *tool* is now two layers: a wrapper for each crystallography program, and pipelines that answer questions by using wrappers (section 5.2). Elsewhere in this note, read "tool" as "pipeline".
- *SAD is not planned,* even after cut-over (sections 8.1, 8.3 and 9.1).
- *Projects span sessions* (section 5.9).
- *A shared record beside the hub's private store,* read-only to other systems, with a version on every record and ids that cross systems; MongoDB at NE-CAT (section 5.3). Outside systems such as remote display rapd3's results themselves (R 11.1 decision 16).
- *"Session" replaces "visit"* throughout, as in the glossary.
- *No Redis in the core* (ADR 0002). Redis stays only at NE-CAT's edges: the sender's input, and optionally an output for events (section 5.3). *Reversed on 2026-11-30 (ADR 0003); see above.*
- The repository question is settled: one public repository, `APS-24ID/rapd3`, with `rapd3-necat` in a private one (section 9.1). *Amended 2026-12-04:* `rapd3-necat` is public too, under `sites/necat/`; only NE-CAT's configuration is private (ADR 0012).

## What changed in this revision (2026-11-28)

The first version of this note was written before the requirements existed. The requirements document checked it (R 8) and found where it held, conflicted or was silent. This revision makes the design answer to those requirements. Sections 2 and 3 (RAPD 2 as it is, and why it is burdensome) and the outside research in sections 4 and 6.2 are kept, with the corrections listed here.

**Facts corrected.**

- RAPD 2 at NE-CAT does not integrate during collection. The first version said it did and cited `src/pipelines/integrate/pipeline.py:477-585`. That code starts the job early and then waits for the last frame (`src/pipelines/integrate/pipeline.py:469-517`). Corrected in sections 4.6, 4.8, 7 and 10.1.
- The first version said that most other facilities lack integration during collection. GM/CA, SLS and ESRF have it (R 5.3.3). Corrected in section 4.8, with a note on the GM/CA source in section 4.6.

**Design changed.**

- *The core installs with pip and needs nothing else.* No dxtbx, DIALS, xia2, conda or pixi in what rapd3 ships. Image headers are read from NXmx files with h5py. Every crystallography program is something a worker finds on its machine (sections 5.0, 5.2, 6.5).
- *SQLite is the default store, at NE-CAT too.* PostgreSQL becomes an option to add when a site needs it (section 5.3).
- *Several pip packages, each installable alone* (section 5.0).
- *Tools answer questions.* Each tool declares which of six questions it answers and returns the common result for that question, so that several tools can answer the same question side by side. mxi is the first integration tool; a thin wrapper on a maintained XDS-driving program is the second; index-plus-strategy is the one port from RAPD 2 (section 5.2).
- *Jobs start when the file is complete.* Nothing runs during collection (section 5.5).
- *New first-class records:* dataset groups with a running summary; samples and projects copied in the Authenticator's shapes; decisions for the collection software with a deadline and a reason; provenance on every result (sections 5.1, 5.8, 5.9).
- *A mixed pool.* A worker states the kinds of job it takes and what it has. Jobs are routed by kind, and a group's extra integrations wait for the standard job (sections 5.4, 6.1, 6.4).
- *Automatic structure solution* from the project's information, built after the core and before cut-over (section 5.10).

**Recommendations changed.**

- RAPD 2's `integrate` pipeline is not ported (*changed 2026-12-24*: its method is rebuilt, ADR 0024) and RAPD 2's pipelines are not called as outside programs. The recommended option in section 7 is new.
- The order of work is redone, with a first usable milestone on one machine (section 8.1).
- The effort estimate is redone for the larger scope: about 17 to 25 person-months to cut-over, against the first version's six to nine months for a smaller scope (section 8.3). It is my inference.
- The open questions the maintainer has answered are removed (section 9.1).

Section 5.12 lists each requirement and where the design covers it.

---

## 1. Summary

**Is it feasible?** Yes, with a larger scope than the first version of this note assumed. RAPD 2 already has the right kinds of work (notice data, decide what to run, run it, record it, show it). What makes it burdensome is not the science. It is that the database, the message queues and the site file are shared by every part, so every part must agree with every other part before one job runs (section 3). A rebuild that removes those shared surfaces is still the right shape. But the requirements make rapd3 more than RAPD 2's functions on a simpler platform: about half of its first release is new function (R 1), and automatic structure solution must exist before NE-CAT cuts over.

**What it looks like (recommendation).** Seven parts around one written contract, shipped as a handful of pip packages.

| Part | Single responsibility |
|---|---|
| **Contract** | The definitions of a job, a result, a decision, a dataset group, a sample and a project, written once and read by Python and TypeScript. |
| **Tools** | The science. A tool is one folder of Python that answers one question (for example "reduce this run") by running maintained programs. It knows nothing about queues, databases or sites. RAPD 2 calls these pipelines. |
| **Hub** | One service that owns the record, the job queue, the decisions and the access rules, behind an HTTP interface. Its database is SQLite by default and is private to it. |
| **Worker** | A small program on each compute machine. It states the kinds of job it takes and what it has, asks the hub for a job, runs the tool, and hands back the result with its provenance. |
| **Watcher** | The beamline adapter. It tells the hub "this snapshot is complete" or "this run is complete". All site-specific knowledge lives in a site package. |
| **Web page** | Shows the record and takes requests, using only the hub's interface. It is built in CI and shipped inside the wheel. |
| **Agent / MCP** | The existing agent layer, re-pointed at the hub's interface. |

**What installs how (recommendation).** `pip install rapd3` gives the contract, hub, worker, command line and web page, with no MongoDB, conda, CCTBX, SBGrid or Node. A pool of more than one machine also needs a Redis or Valkey server beside the hub; a single machine does not (ADR 0003). Its dependencies are all on PyPI as wheels (verified 2026-11-28, section 5.0). `pip install rapd3-pipelines mxi` adds tools and one reduction program, which is enough to reduce an NXmx dataset on a machine that has only Python. Every other crystallography program is found on the machine, never bundled.

**The compute pool (recommendation).** A table of jobs inside the hub, with jobs handed to workers and their reports returned through Redis streams (ADR 0003). A machine joins by starting the worker with the addresses of the hub and its Redis and the worker's own Redis user, and leaves by stopping it. Each worker states which kinds of job it takes, so machines kept for snapshots are never given integrations. One job runs on one machine. This is the same shape as the GitLab runners the team already operates (`docs/ci_runners.md:12-41`). It needs no Slurm and no cluster manager.

**How much of RAPD 2 to reuse (recommendation).** Less than the first version proposed.

- *Port one pipeline:* index-plus-strategy, because mxi calculates no strategy and nothing maintained replaces it.
- *Do not port `integrate`.* It is 3,056 lines of orchestration around the program being replaced. Carry over its judgement (the resolution rule, the failure conditions it learned to recover from) as rules and test cases.
- *Do not call RAPD 2's pipelines as outside programs.* That needs a full RAPD 2 install on the worker, which the ease-of-use targets rule out. RAPD 2 is the reference by running in production beside rapd3.
- *Carry over:* the NE-CAT stream reader and the snapshot, pair and run logic; the agent layer's design, access policy and sign-in; the structure-search and molecular-replacement code as the starting point for the structure tools; the bundle with checksums; the 3D viewer. Section 7 has the full list.

**The first usable milestone (recommendation).** One machine, nothing installed but Python: `pip install`, one command to start, one command to process an NXmx dataset with mxi, and the result on the web page with its statistics, verdict and provenance. About ten weeks. Before that, two weeks of measurement on NE-CAT's own data decide whether the two tightest timing targets are reachable (section 8.1).

**Rough size (inference).** About 17 to 25 person-months of focused work to cut-over at NE-CAT: 14 to 19 for the core, 2.5 to 4 for structure solution, and about 1 to 1.5 for cut-over and the import of old results. *Revised 2026-12-02:* old results are not imported, which removes 2 to 3 weeks (section 8.3, row 22). The first version's six to nine months did not cover dataset groups, samples and projects, decisions, provenance, search, bundles, image display or structure solution. Section 8.3 gives the basis.

**What the design cannot yet promise (section 9).** The snapshot answer under 30 seconds and final data within 2 minutes on one machine depend on program run times that have not been measured on the machines rapd3 will use. The decision exchange needs agreement with the owner of the collection software. Several pieces depend on changes to the Authenticator's schemas that nobody has yet been named to approve.

---

## 2. RAPD 2 as it is

### 2.1 Sizes

Lines of tracked source, counted with `git ls-files` and `wc -l` on 2026-11-27.

| Area | Files | Lines | What it is |
|---|---:|---:|---|
| `src/pipelines/` | 81 `.py` | 36,933 | 14 pipelines: analysis, autoproc, dials, dimple, fastdp, fastep, index, integrate, merge, mintegrate, mr, mxi, sad, xia2 |
| `src/plugins/` | 27 | 17,355 | Wrappers and parsers for single programs (`labelit.py` 1,931; `parse.py` 3,266; `summary.py` 1,772; `xds.py` 238) |
| `src/utils/` | 34 | 18,450 | Shared helpers, including vendored `smartie.py` (3,694) and `xray_importer.py` (2,415) |
| `src/sites/` | 46 | 18,105 | Site files, cluster adapters, site detector modules, gatherers, per-beamline monitors. About 3,660 lines are `.py` site modules that the loader no longer reads (`src/utils/site.py:62-73` matches only `*.yaml`) |
| `src/testing/` | 52 | 11,446 | Unit tests, mostly for the agent layer and CI tooling |
| `src/agent/` | 25 | 8,265 | Ops layer, MCP server, CLI, dashboard, `rapd-connect` |
| `src/detectors/` | 43 | 7,325 | Generic detector modules, about 3,580 lines of which are `py27/` copies |
| `src/generators/` | 13 | 4,480 | `rapd.generate` scaffolding |
| `src/launch/` | 12 | 3,279 | Launcher manager, launcher, `rapd.launch`, adapters |
| `src/database/` | 3 | 2,999 | MongoDB and Redis adapters |
| `src/control/` | 4 | 2,064 | `rapd.control` |
| `src/monitors/` | 8 | 737 | Older monitors |
| **Python total** | | **about 131,700** | |
| `ui/frontends/` | 230 `.ts`, 66 `.html` | 26,778 + 9,229 | Angular 22, Nx monorepo, apps `frontend` and `dev-frontend`, libs `mx` and `shared` |
| `ui/backends/` | 119 `.ts` | 10,937 | NestJS 12 |

Inference: the part the maintainer has already declared open to replacement (control, launch, sites, database adapters, monitors) is about 27,000 lines. The science (pipelines, plugins, the science half of utils, detectors) is about 75,000 lines. The web UI is about 47,000 lines.

### 2.2 How a job travels from a new image to a result on screen

Each numbered step is a separate process or a separate hop. The description is for the NE-CAT site file.

1. **Something outside the repository writes image and run records to Redis streams.** The stream names are set in the site file (`src/sites/necat.yaml:178-196`).
2. **The image monitor**, a thread inside `rapd.control`, reads the stream through a consumer group, acknowledges each entry after handling it, reclaims stalled entries and keeps a dead-letter stream (`src/sites/monitors/image_monitors/24-ID-E.py:201-343`). This is the one hop with proper delivery guarantees.
3. **The controller decides what to run.** `Controller.add_image` works out whether the image is a snapshot, a pair or part of a run and builds a command with a pipeline's handler module (`src/control/controller.py:431`, `:620`, `:726`). It pushes the command onto the Redis list `RAPD_JOBS` (`src/control/controller.py:410-417`).
4. **The launcher manager**, another thread inside `rapd.control`, pops the command and pushes it onto the Redis list owned by one launcher (`src/launch/rapd_launcher_manager.py:159-160`, `:275`). It chooses the launcher by walking `launcher_adapter_settings` in the site file and taking the first live one whose `job_types` match (`:192-209`). "Live" means a Redis key `OW:<job_list>` exists (`:122`), which the launcher refreshes with a 30-second expiry (`src/utils/overwatch.py:56`, `:176-181`). If none is live, the job is parked on `RAPD_JOBS_WAITING` (`:281`).
5. **`rapd.launcher`**, a separate long-running process on a machine whose IP address matches an entry in the site file (`src/launch/rapd_launcher.py:222-245`), pops the command from its list (`:147-152`) and calls its adapter.
6. **The Slurm adapter** writes the command to a file on shared storage (`src/launch/launcher_adapters/slurm.py:155-160`), builds the command line `rapd.launch -vs <site> <file>` (`:166`) and starts a thread that calls the site's cluster adapter (`:189-206`).
7. **The cluster adapter** prepends `module load ...` and `conda activate` lines chosen by matching substrings of the command (`src/sites/cluster/necat.py:265-299`), submits a batch job through `pyslurm` (`:471-488`) and polls its state every two seconds (`:530-549`).
8. **Slurm** starts the batch job on a node.
9. **`rapd.launch`** on that node loads the site file, imports the pipeline module by name and starts it (`src/launch/rapd_launch.py:228`, `:131-137`, `:101-104`).
10. **The pipeline** runs external programs. Depending on the pipeline it submits again from inside, through the same cluster adapter or with a literal `srun` prefix (section 3.2).
11. **The pipeline pushes its result** onto the Redis list `RAPD_RESULTS` using its own Redis connection (`src/utils/communicate.py:85-103`).
12. **The controller's server thread** pops from `RAPD_RESULTS` and `RAPD_UI_REQUESTS` (`src/control/control_server.py:96`), and `handle_pipeline_communication` saves the result to MongoDB and publishes it on the Redis channel `RAPD:RESULT:GENERIC` (`src/control/controller.py:1520-1541`). The save writes two documents: one in `results` and one in a collection named from the message, `<data_type>_<type>_results` (`src/database/mongodb_adapter.py:868-902`).
13. **The NestJS backend** subscribes to `RAPD:RESULT*` (`ui/backends/backend/src/gateways/client-websocket/client-websocket.gateway.ts:1481`) and forwards to browsers over socket.io.
14. **The Angular app** receives it (`ui/frontends/libs/mx/src/lib/services/websocket.service.ts:305`) and the pipeline's own component renders it.

A request from the UI or the agent travels the other way: it is pushed to `RAPD_UI_REQUESTS` (`client-websocket.gateway.ts:449-454`; `src/agent/ops/submit.py:24`), popped by the controller, and routed through a 13-branch `if/elif` chain to that pipeline's `ui_handler` (`src/control/controller.py:1596-1630`), which builds the command and pushes it to `RAPD_JOBS`.

### 2.3 The second execution path

Every pipeline also has a `commandline.py` that reads the image header itself and runs the same `RapdPipeline` class in-process (`CLAUDE.md`, "Pipelines and plugins"). The agent layer's RUN operations already use this path as a product: they run `source local_run_env.sh && rapd.<pipeline> ...` in a chosen work directory, then find `result.json` and return a uniform envelope with status, exit code, outputs and a log tail (`src/agent/ops/run.py:1-22`, `:209`, `:297`).

Inference: this is the most important fact for the rebuild. The contract rapd3's worker needs ("run a command in a directory, collect a result file") already exists, is tested, and works without any of the machinery in steps 3 to 12.

---

## 3. Why it is burdensome

### 3.1 Pain point 1: too many daemons and settings that must agree

**Long-running processes (verified).**

| Process | Evidence |
|---|---|
| Redis, optionally with Sentinel | `src/sites/necat.yaml:150-158` |
| MongoDB | `src/sites/necat.yaml:140-143` |
| `rapd.control`, wrapped in the in-house supervisor `overwatch.py` | `install/create_scripts.sh:33` |
| ...containing four threads: result server, launcher manager, run monitor, image monitor | `src/control/controller.py:140-170` |
| `rapd.launcher`, one per adapter per machine, each wrapped in `overwatch.py` | `install/create_scripts.sh:40`; `src/sites/necat.yaml:364-396` |
| Slurm: a controller daemon, a daemon on every node, MUNGE on every node, and an identical `slurm.conf` listing every node | <https://slurm.schedmd.com/quickstart_admin.html> |
| NestJS backend and the MCP server, under pm2 | `docs/runbooks/auth0-cutover.md:17-19` |
| Whatever feeds the Redis ingest streams | outside the repository: no code under `src/` writes to them |

`rapd.control` and the launcher are started by scripts that background them with `&` and stop them with `ps | grep | xargs kill -9` (`scripts/restart_rapd_control.sh:35`, `:43`; `scripts/restart_rapd_launcher_slurm.sh:34`, `:42`).

**Settings that must agree before one job runs (verified).**

1. The same site name on the control host, the launcher host and every compute node (`src/launch/rapd_launch.py:214-232`).
2. Eighteen environment variables referenced by the NE-CAT site file, resolved the same way in each of those processes. A missing one becomes `None` with only a warning on stderr (`src/utils/site.py:198-211`).
3. The launcher machine's IP address must equal an `ip_address` entry, or the launcher exits (`src/launch/rapd_launcher.py:222-264`). The address is found by opening a UDP socket toward a public address (`src/utils/site.py:39-50`).
4. The `-a` argument given to the launcher must equal that entry's `adapter` (`src/launch/rapd_launcher.py:238-245`).
5. The entry's `job_list` is a Redis list name used in three places: the launcher pops it (`rapd_launcher.py:267`), the manager pushes to it (`rapd_launcher_manager.py:275`), and its heartbeat key is `OW:` plus that name (`rapd_launcher_manager.py:122`).
6. The entry's `job_types` must contain the command or `ALL` (`rapd_launcher_manager.py:202-209`).
7. Two lock files (`src/sites/necat.yaml:239`, `:336`). `lock_file` returns `True` when no path is given (`src/utils/lock.py:61-63`), and the launcher treats `True` as "another instance is running" and exits (`src/launch/rapd_launcher.py:377-379`), so the launcher cannot run with locking turned off even though the comment says it can.
8. The `cluster_adapter` module path (`necat.yaml:330`) and, inside that module, partition names that must exist in Slurm (`src/sites/cluster/necat.py:70-88`) and environment-module names and versions that must exist on the nodes (`:273-290`).
9. A shared `launch_dir` visible to both the launcher host and the compute node, because the command travels as a file (`slurm.py:157`).
10. Queue names hard-coded in code: `RAPD_JOBS`, `RAPD_JOBS_WAITING`, `RAPD_RESULTS`, `RAPD_UI_REQUESTS`, `RAPD:RESULT:GENERIC`.

**The agreements already drift (verified).**

- The start-up echo is sent to `RAPD_ECHO_JOBS` (`src/control/controller.py:408`), but the configured echo launcher listens on `RAPD_ECHO_JOBS_2` (`src/sites/necat.yaml:389`).
- The shell adapter reads `settings["launch_dir"]` from its launcher entry (`src/launch/launcher_adapters/shell_simple.py:78`, `:89`), but that key is commented out in every NE-CAT entry (`src/sites/necat.yaml:370`, `:382`, `:392`).
- The test site uses the key `launcher_settings` (`src/sites/rapd_test.yaml:163`) where the code reads `launcher_adapter_settings`, so the launched path cannot be exercised on the test site at all.
- The generated `rapd.gather` command points at `src/gather/rapd_gather.py` (`install/create_scripts.sh:36`), and there is no `src/gather/` directory.

Inference: none of these agreements is checked when a process starts. Each surfaces later, inside a thread, as a missing key or a job that never moves.

### 3.2 Pain point 2: two layers of cluster coupling

**Layer one (verified).** The launcher submits the whole pipeline as a Slurm batch job (`slurm.py:166`, `:189-206`; `src/sites/cluster/necat.py:334-345`). Resources come from a table in site code keyed by command name, for example four tasks of 24 cores for INTEGRATE (`necat.py:129-133`).

**Layer two (verified).** The pipeline then reaches for the cluster again from inside:

- Twelve of the fourteen handler modules read `site["cluster_adapter"]` to set core counts, and two of them build an `srun` prefix into the command (`src/pipelines/sad/handler.py:145-154`; `src/pipelines/fastep/handler.py:158-164`; the same check appears in the analysis, autoproc, dials, dimple, fastdp, merge, mintegrate, mr, mxi and xia2 handlers).
- The MR, analysis, SAD and DIMPLE pipelines set a literal prefix `module load ccp4 conda rapd; conda activate rapd2; srun -n 1 -c 1 /bin/sh` (`src/pipelines/mr/pipeline.py:170-172`; `src/pipelines/analysis/pipeline.py:171-182`; `src/pipelines/sad/pipeline.py:180-182`; `src/pipelines/dimple/pipeline.py:151`).
- The index pipeline swaps its subprocess launcher for the cluster adapter's `process_cluster` (`src/pipelines/index/pipeline.py:316-351`), and the Labelit plugin does the same (`src/plugins/labelit.py:149-182`).
- The integrate pipeline has the same switch (`src/pipelines/integrate/pipeline.py:254-297`), with a comment saying it is not fully tested because the conditions do not apply at NE-CAT.
- A decorator in the cluster adapter decides, by matching substrings of each command, whether a sub-job becomes `sbatch` or gets `srun -n -c` put in front (`src/sites/cluster/necat.py:303-350`).
- XDS spreads its sub-jobs across nodes through a site-edited `forkxds` that calls `srun`, which lives outside the repository (`necat.py:165`, `:310`).

**The off-cluster consequence (verified).** The MR pipeline needed a guard that checks whether `srun` is on the PATH, with a comment explaining that without it Phaser never starts on a laptop (`src/pipelines/mr/pipeline.py:163-176`). The test site inherits NE-CAT's cluster adapter (`src/sites/rapd_test.yaml:150`). `CLAUDE.md` lists this under "Gotchas that bite locally".

Inference: the science code knows the name of NE-CAT's conda environment and module system. That is why pipelines do not run cleanly elsewhere, and it is why "one job on one machine" is a real simplification and not only an operations change: it lets every one of these branches be deleted.

### 3.3 Pain point 3: a full RAPD install on every compute node

**Verified.**

- The batch script that runs on a node loads thirteen environment modules and activates a conda environment before calling `rapd.launch` (`src/sites/cluster/necat.py:277-280`).
- `rapd.launch` loads the full site file on the node (`src/launch/rapd_launch.py:228`), so the node needs every environment variable the site file references, including the database and Redis credentials.
- The pipeline opens its own Redis connection to return its result (`src/utils/communicate.py:85-103`), so every node needs network access to Redis.
- Installing RAPD means creating a conda environment with DIALS and CCTBX, optionally adding Phaser from a second channel, cloning, and running `install.sh`, which generates the `bin/` dispatchers for that checkout (`install/README.md:12-38`; `CLAUDE.md`, "Environment"). SBGrid must not be active during the install (`install/README.md:43`, `:241-243`).
- A local run needs four things composed in order: SBGrid, the conda environment, `rapd.shrc` and a site name, plus special cases for autoPROC, fast_dp and Apple-silicon `curl` (`src/agent/local_run_env.sh:5-10`, `:63-88`, `:137-143`).
- Production runs from more than one checkout: the launcher script's own comments distinguish a default module and a production module pointing at different trees (`scripts/restart_rapd_launcher_slurm.sh:4-8`), and the runbook lists control and the launcher as running from different install locations (`docs/runbooks/auth0-cutover.md:23`).

Inference: a compute node carries the site's secrets and can write to the control plane. Besides being heavy to set up, that means a node cannot be an "ordinary computer" in the sense the maintainer wants.

### 3.4 Pain point 4: hard to see and recover

There are about ten hops between "controller decided" and "result saved" (section 2.2, steps 3 to 12). At each one the job can vanish without a record.

| Hop | What can go wrong | Evidence |
|---|---|---|
| Manager pops `RAPD_JOBS` | The pop removes the message. A crash before the push loses it. | `rapd_launcher_manager.py:160` |
| Manager loop | The exception handlers are commented out, so any exception ends the thread while `rapd.control` keeps running. An INTEGRATE message is indexed at `["preferences"]["xdsinp"]` only to print it. | `rapd_launcher_manager.py:144-151`, `:171-183`, `:254-260` |
| No launcher live | The job goes to `RAPD_JOBS_WAITING` with a debug-level log line only. | `rapd_launcher_manager.py:281-285` |
| Launcher pops its list | Destructive pop again. | `rapd_launcher.py:149` |
| Launcher start | IP or adapter mismatch ends the process with exit code 9 and a printed message. | `rapd_launcher.py:246-264` |
| Shell adapter | `Popen` with no handle kept, no exit code read, no limit on how many run at once. | `shell_simple.py:99` |
| Slurm submit | The job id is printed and never stored. No time limit is set. | `src/sites/cluster/necat.py:471-489` |
| Slurm finish | FAILED, TIMEOUT, NODE_FAIL and COMPLETED all simply end the wait. The return code line is commented out. | `necat.py:505-528`, `:575-576` |
| Pipeline | Only the pipeline writes its own status. If it is killed, nothing writes a final state. | `src/utils/communicate.py:95-103` |

**Verified.** Logs for one job are spread over the control log, the launcher log (`scripts/restart_rapd_control.sh:13`; `scripts/restart_rapd_launcher_slurm.sh:34`), a per-launch log named after the command file (`src/launch/rapd_launch.py:166-179`), a `job_submit_log` in the work directory (`slurm.py:144`), and Slurm's own logs.

Inference: there is no record anywhere that says "job X is in state Y on machine Z". A job is a JSON message that moves between Redis lists, then a file, then a Slurm job whose id is discarded. That, more than any single bug, is why a silent failure is hard to place.

### 3.5 Pain point 5: why adding things takes so long

#### (a) A new pipeline with a UI result

The FastEP pipeline is a recent, complete example. Its first commit is dated 2026-03-10 and it merged on 2026-10-24, with two follow-up merges on 2026-10-26 (`git log` for `src/pipelines/fastep`).

- The main merge (`eed087b0`) touched **33 files**: 3,142 lines added.
- The first follow-up (`a48e83ef`) touched 4 more files that had been missed: the session panel's list of result types, the project panel, a logo and its CSS.
- The second follow-up (`3eddc642`) fixed the cluster adapter's resource table.

What has to be touched, verified by searching for `fastep` across the tree:

| Layer | Files | Evidence |
|---|---|---|
| Pipeline package | `commandline.py` (273 lines), `handler.py` (190), `info.py`, `pipeline.py` (996), `test.py`. The generator creates all but `handler.py`. | `src/generators/pipeline.py:96-278` |
| Command-line wrapper | One line | `install/create_scripts.sh:35` |
| Controller | An import and an `elif` branch | `src/control/controller.py:69`, `:1629-1630` |
| Cluster adapter | Three tables: partition, pipeline resources, task resources | `src/sites/cluster/necat.py:81`, `:143`, `:200` |
| Backend | A new schema file, registered in the module and injected into the service in four places | `ui/backends/backend/src/results/results.module.ts:41`, `:102`; `results.service.ts:24`, `:103-105`, `:146`, `:283` |
| Frontend component | Four new files (350 lines of TypeScript, 356 of HTML) | `ui/frontends/libs/mx/src/lib/pipelines/fastep/fastep-1899/` |
| Frontend registries | Library export; an import and three route entries; the dev app's import, list and template switch; the session panel's list; the project panel | `libs/mx/src/index.ts:49`; `apps/frontend/src/app/app.routes.ts:34`, `:121`, `:204`, `:300`; `apps/dev-frontend/src/app/app.component.ts:20`, `:47`, `:74`; `app.component.html:69-72`; `mainpanel-session-mx.component.ts:102`; `mainpanel-project-mx.component.ts:143` |
| Request form | The SAD set-up dialog, edited to offer FastEP | `libs/mx/src/lib/dialogs/mx-dialog-sad-setup/` |
| Agent, if it should be launchable | Allow-list in the site file, a command builder, an MCP tool | `src/sites/necat.yaml:53-66`; `src/agent/ops/command_builders.py:232`, `:270` |

That is about a dozen existing files edited in about thirty places, across three runtimes, plus about eleven new files.

**Names that must match by hand (verified).**

- A four-character pipeline ID must appear identically in `pipeline.py`, the Angular class name, the component selector and the directory name (`docs/ui.md:60-77`), and again in the dev app's `knownPlugins` list (`app.component.ts:69-84`).
- The upper-case command string (`FASTEP`) must match in the controller's `elif`, three tables in the cluster adapter, the handler and the UI.
- The MongoDB collection name is computed in Python from two fields of the result message (`src/database/mongodb_adapter.py:868-875`) and typed out again in TypeScript (`ui/backends/backend/src/results/schemas/fastep_result.schema.ts:7`), with a third spelling as a model key (`results.service.ts:146`).

**The same schema written several times (verified).**

- A pipeline's inputs are defined in its `commandline.py`, again in its `handler.py` for UI requests, again in the Angular dialog, and again in the agent, whose builders are documented as "mirroring" the dialogs (`src/agent/ops/command_builders.py:232`, `:270`).
- A pipeline's result has no schema at all. The backend's per-pipeline schema declares only `repr` and `result_id` (`fastep_result.schema.ts:8-19`), so the 356-line HTML template reads result fields by convention from whatever `pipeline.py` wrote.

**Boilerplate copied, not shared (verified).** Each pipeline class inherits from `multiprocessing.Process` and a Redis mixin (`src/pipelines/fastep/pipeline.py:79`) and defines its own copy of the life-cycle methods: `check_dependencies` in 14 pipelines, `clean_up` in 13, `handle_return` in 13, `write_json` in 14, `print_credits` in 14. Wrapping xia2, which is itself a complete pipeline, takes 829 lines of `pipeline.py`, 701 of `commandline.py` and 263 of `handler.py`.

**Why it takes one person a long time (inference).** There are four causes, in order of weight.

1. *No contract.* The result's shape lives in the author's head, so the Python author and the UI author (often the same person on different days) must rediscover it by reading each other's code.
2. *Hand-kept registries.* At least nine lists name every pipeline. Missing one produces no error, only a result that does not appear, which is exactly what the two FastEP follow-up merges fixed.
3. *A custom page per pipeline.* Every result needs its own Angular component even when it is a statistics table, a few plots and some files.
4. *No way to test a piece alone.* A pipeline cannot be constructed without a site and a full command, so the only test is a real run against real data, and the UI can only be checked against a saved result.

#### (b) A new detector or beamline

**Verified.**

- A generic detector module (`src/detectors/dectris/dectris_eiger2_16m.py`, 274 lines) and a site detector module (`src/sites/detectors/necat_dectris_eiger2_16m.py`, 471 lines). The site module holds a hand-written regular-expression parser for the image header (`:217-336`), the file-name template rules (`:98-170`) and the XDS input template (`:71-95`).
- An entry in a registry keyed by vendor type and **serial-number string** (`src/detectors/detector_list.py:29-78`). The same NE-CAT detector appears twice because its header string changed.
- A per-beamline YAML file for limits and beam parameters (`src/sites/sources/24-ID-E.yaml`), and the beamline's name in the site file's `sources` list and in each launcher entry's `site_tags` (`src/sites/necat.yaml:78-80`, `:371-373`).
- A per-beamline image monitor module (346 lines) and run monitor module (425 lines), selected by the site file, which names one beamline (`src/sites/necat.yaml:253`, `:276`), with stream names that also name that beamline (`:181-193`).
- Fifteen site detector modules exist, 6,158 lines in total, and every generic detector module has a `py27/` twin.

Inference: what RAPD knows about one beamline is spread over six or more files in four directories, and half of it is code. The header parser is rewritten for each site even though the image format belongs to the detector vendor. dxtbx, which RAPD already installs with CCTBX, ships 129 format classes covering Eiger, Pilatus, ADSC and Rayonix (<https://api.github.com/repos/cctbx/dxtbx/contents/src/dxtbx/format>). RAPD imports dxtbx in one place but reads headers with its own regular expressions and the older `iotbx` image factory (`src/detectors/detector_utils.py:39-43`, `:138`). The first version of this note went on to recommend dxtbx for rapd3's headers. That is withdrawn, because pip cannot install dxtbx (section 5.2).

#### (c) A new compute machine

**Through Slurm (verified).** The machine must be added to Slurm by an administrator, sit in a partition that the cluster adapter names (`src/sites/cluster/necat.py:70-88`), carry the environment modules and conda environment the adapter loads (`:273-290`), mount the shared `launch_dir` and work directories, and have the site's environment variables.

**Without Slurm (verified).** Add an entry to `launcher_adapter_settings` with a unique Redis list name, the machine's IP, a tag and job types (`src/sites/necat.yaml:364-396`). Restart `rapd.control`, because the manager reads the list of launchers once when its thread starts (`src/launch/rapd_launcher_manager.py:104-108`). Install RAPD in full on the machine. Start `rapd.launcher` there by hand.

**And then it adds no capacity (verified).** The manager sends each job to the *first* live launcher whose job types match (`rapd_launcher_manager.py:202-209`), and the site file's own comments describe a second launcher as a standby that takes over only when the first goes offline (`src/sites/necat.yaml:345-351`). The shell launcher's `njobs` pool does not run jobs in parallel either: the adapter is called before being handed to `apply_async` (`src/launch/rapd_launcher.py:210`).

Inference: in RAPD 2 the only way to spread work over machines is Slurm. That is the strongest reason the launch path cannot simply have Slurm removed. The pool has to be designed.

---

## 4. What comparable facilities do

Judgements of "adopt", "learn from" and "too heavy" in this section are inferences.

### 4.1 Diamond Light Source

- **Zocalo and python-workflows.** Zocalo describes itself as infrastructure for automated processing. Long-running *services* consume queues; *wrappers* run on demand around unaware software such as xia2, typically as cluster jobs; *recipes* are data that wire one step's output to the next; a *dispatcher* is the single entry point that resolves all metadata once; a separate writer service buffers results if the database is down (<https://raw.githubusercontent.com/DiamondLightSource/python-zocalo/main/README.rst>). It needs a message broker (ActiveMQ or RabbitMQ) and a log stack (<https://zocalo.readthedocs.io/en/latest/getting_started.html>), and submits to compute through Slurm's REST interface (<https://raw.githubusercontent.com/DiamondLightSource/python-zocalo/main/src/zocalo/util/slurm/__init__.py>). The services that do the real work are in the Diamond-specific `dlstbx` package (<https://api.github.com/repos/DiamondLightSource/python-dlstbx/contents/src/dlstbx/services>). BSD-3-Clause, active.
  *Too heavy to adopt. Worth learning: a single dispatcher, recipes as data, "wrapper" as the only place that knows a program's command line, and a separate decision step (Diamond calls it `mimas`) for "what should run on this data".*
- **ISPyB and SynchWeb.** ISPyB is a MariaDB schema; I counted 205 `CREATE TABLE` statements (<https://raw.githubusercontent.com/DiamondLightSource/ispyb-database/main/schemas/ispyb/tables.sql>). SynchWeb is a PHP and Vue web application that requires it (<https://github.com/DiamondLightSource/SynchWeb>).
  *Too heavy as a whole. Worth learning: the `AutoProc*`, `ProcessingJob*` and `AutoProcProgramAttachment` tables are a proven vocabulary for processing results. NSLS-II adopted ISPyB plus SynchWeb for display instead of building its own (<https://nsls-ii.github.io/lsdc/architecture/overview.html>), which shows the cost of that route: their acquisition system also keeps MongoDB-backed services beside it.*
- **xia2, DIALS, dxtbx, fast_dp, DIMPLE.** DIALS and xia2 are at 3.31.0 (2026-11-03), BSD-3-Clause, and on conda-forge (<https://api.github.com/repos/dials/dials/releases/latest>; <https://anaconda.org/conda-forge/dials>; <https://anaconda.org/conda-forge/xia2>). xia2 offers DIALS and XDS pipelines (<https://xia2.github.io/using_xia2.html>) and writes `xia2.json`, mmCIF and merging-statistics JSON (<https://raw.githubusercontent.com/xia2/xia2/main/src/xia2/cli/xia2_main.py>; <https://xia2.github.io/program_output.html>). fast_dp is 2.0 (2026-03-04), Apache-2.0 (<https://pypi.org/pypi/fast_dp/json>). DIMPLE is Apache-2.0 and part of CCP4 (<https://ccp4.github.io/dimple/>).
  *Adopt as programs a worker finds, not as dependencies: none of DIALS, xia2 or dxtbx can be installed with pip (R 5.3.1). RAPD 2 already wraps all of these; the wrappers can become much thinner.*

### 4.2 ESRF

- ESRF MX runs several pipelines on every data set: its own XDS-based fast pipelines, EDNA autoprocessing, autoPROC, XDSAPP and xia2-DIALS, then SAD, MR and DIMPLE steps (<https://www.esrf.fr/UsersAndScience/Experiments/macromolecular-crystallography-x-ray-imaging-scattering-mxis/How_to_use_our_beamlines/Run_Your_Experiment/automatic-data-processing>).
- **EDNA2** is a Python 3 rewrite of EDNA organised as tasks with JSON in and JSON out and per-site configuration. It includes characterisation, Dozor, XDS and Mosflm tasks (<https://github.com/olofsvensson/edna2>; <https://api.github.com/repos/olofsvensson/edna2/contents/src/edna2/tasks>). MIT. It is essentially one group's code and the public repository lags the PyPI release.
  *Learn from. The task shape (JSON in, JSON out) is the same shape recommended below for pipelines. EDNA2 is also the nearest outside equivalent to RAPD's index-plus-strategy pipeline, so it is the comparison to make before deciding whether to keep that code.*
- **Ewoks** runs workflow graphs and schedules through Celery (<https://ewoks.readthedocs.io/en/latest/>; <https://pypi.org/pypi/ewoksjob/json>). *Learn from only.*
- ESRF is moving from ISPyB to a generic metadata catalogue with technique-specific viewers, backed by Oracle and ActiveMQ (<https://indico.elettra.eu/event/47/contributions/1001/attachments/237/622/ISPyB_MXCube%20Nov%202024%20ELETTRA%20ESRF.pdf>). *Too heavy.*

### 4.3 MXCuBE

MXCuBE is data-collection control, not processing (<https://www.mxcube.org/mxcube/>). Its link to result stores is an abstract interface with several implementations, one of which writes to two stores at once during a migration (<https://mxcubecore.readthedocs.io/en/latest/dev/lims-integration.html>). *Learn from: the dual-write adapter is a clean way to run an old and a new store side by side.*

### 4.4 NSLS-II

- **Tiled** is a data-access service whose catalogue lives in an SQL database, either PostgreSQL or SQLite (<https://raw.githubusercontent.com/bluesky/tiled/main/docs/source/explanations/architecture.md>). BSD-3-Clause, version 0.2.23, classified beta (<https://pypi.org/pypi/tiled/json>). *Learn from: it is a maintained precedent for one code base that runs on SQLite on a laptop and PostgreSQL in a data centre. It is array-oriented and not a fit for RAPD's result documents.*
- The MX beamlines' acquisition system launches fast_dp, Dozor, DIALS and XDS and inserts into ISPyB for SynchWeb (<https://nsls-ii.github.io/lsdc/architecture/overview.html>). A fragment-screening workflow there uses Prefect and stores what it gathers in SQLite (<https://raw.githubusercontent.com/NSLS2/fragflows/main/README.md>).

### 4.5 Global Phasing autoPROC

autoPROC wraps XDS, POINTLESS, AIMLESS and STARANISO (<https://www.globalphasing.com/autoproc/manual/autoPROC1.html>). The current release is dated 2026-04-24 (<https://www.globalphasing.com/autoproc/ReleaseNotes/ReleaseNotes-autoPROC_snapshot_20260424.txt>). It is free to academics with a licence key renewed yearly, and the licensee may not copy or transfer it (<https://www.globalphasing.com/autoproc/manual/installation/common/production_academic_licence.html>). It writes an ISPyB-compatible XML file per merged data set by default (<https://www.globalphasing.com/autoproc/manual/appendix1.html>). *Adopt as an optional pipeline behind a thin wrapper that reads that XML. It cannot be bundled.*

### 4.6 APS

- **APS Data Management** handles custody and distribution of raw data, with Globus access and a simple workflow service whose workflows are ordered shell stages with outputs captured by regular expression (<https://git.aps.anl.gov/DM/dm-docs/-/wikis/DM/Beamline-Services/Workflow-Processing-Service>). Its documentation lists a deployment page for sector 24 (<https://git.aps.anl.gov/DM/dm-docs/-/wikis/DM/Deployments>). *Possibly adopt for raw-data custody and user download. It has no MX result model or viewer, so it does not replace anything in RAPD.*
- **GM/CA** starts three XDS jobs on 25%, 50% and 100% of the images when collection starts, then fast_dp, autoPROC and xia2-DIALS, and writes one self-contained HTML summary into the data directory (<https://www.gmca.aps.anl.gov/computing/jbluice-autoprocessing.html>). *Learn from: the HTML summary travels home with the data and needs no server.* Note added 2026-11-28: that page refused reading when the requirements research tried it, and the facility's 2014 paper describes re-starting XDS from the first image as each sweep is recorded (R 5.3.3). Both accounts describe processing during collection.
- I found no current public documentation for processing software at the other APS MX sectors, or APS-U-era guidance on MX processing.

### 4.7 Others, briefly

SSRL runs autoPROC through its own pipeline and shows Slurm job information to staff (<https://smb.slac.stanford.edu/facilities/software/blu-ice/processing_tab.html>). SLS processes everything with a fast method by default and offers autoPROC and DIALS (<https://www.psi.ch/en/sls/pxi/data-processing>). EMBL Hamburg P14 lists XDS, EDNA fast processing and autoPROC on a dedicated cluster (<https://www.embl.org/groups/macromolecular-crystallography/beamline-p14/>).

### 4.8 What this adds up to

**Inference.**

1. Every facility runs the same few maintained programs. The facility-specific part is the layer around them: when to trigger, where to run, where to record, how to show. That layer is what RAPD is.
2. Nobody's layer is adoptable by a one-person team. Each assumes a broker, a large relational schema, Slurm or Kubernetes, and an operations group.
3. The ideas worth taking are small: a single dispatcher, a decision step kept apart from execution, wrappers that own a program's command line, a result vocabulary borrowed from ISPyB, a store that scales from SQLite to PostgreSQL, and a self-contained summary file.
4. RAPD has one thing most of these lack: strategy calculation tied to the beamline. *Corrected 2026-11-28.* The first version also claimed "integration that starts while the run is still being collected" and cited `src/pipelines/integrate/pipeline.py:477-585`. At NE-CAT that code starts the job on the first frame and then waits for the last one before it runs XDS (`src/pipelines/integrate/pipeline.py:469-517`; the wait is at `:743-769`). GM/CA, SLS and ESRF are the facilities that do process during collection (R 5.3.3). rapd3 will not (R 11, decision 2).
5. *Added 2026-11-28.* Since the first version was written the requirements research examined mxi, a program from NE-CAT's own organisation that takes NXmx images to scaled intensities, installs with pip and needs no CCTBX (R 5.3.7). It is expected to become the default integrator, and it is why section 5.2 does not port RAPD 2's `integrate`.

---

## 5. The design for rapd3

*This section was rewritten on 2026-11-28. Everything in it is recommendation unless it is marked as a requirement, as verified or as inference.*

### 5.0 Where the boundaries go, and what is installed where

Inference: in RAPD 2 three things are shared by every part and owned by none: MongoDB's document shapes, Redis's list names, and the site file. Every pain point in section 3 runs through one of them. So the boundaries are drawn so that each of those three has exactly one owner.

- Only the **hub** touches its working store, holds the queue and writes the shared record (section 5.3). Other systems may read the shared record but never write it.
- Only a **site package** knows about the beamline and the systems around it.
- Only the **worker** knows about the machine it runs on.
- A **pipeline** knows only its job, its work directory and the wrappers it uses.
- A **wrapper** knows only one crystallography program.
- Everything that crosses a boundary is defined in the **contract**.

```
 beamline ──▶ SENDER ───"data ready"───▶ ┌───────────────── HUB ─────────────────┐ ◀── WEB PAGE
 Authenticator ──▶ SAMPLE ADAPTER ───────▶ │ record · jobs · decisions · groups     │ ◀── AGENT / MCP
 collection software ◀── decisions ─────── │ samples and projects (copies) · events │ ◀── COMMAND LINE
                         outcome ────────▶ │ access rules · SQLite, private         │
                                           └───────▲────────────────┬───────────────┘
                     jobs, claim, heartbeat, events: Redis streams   │
                                                   │                ▼
                                                WORKER ──runs──▶ PIPELINE ──▶ WRAPPERS ──▶ mxi, XDS, Phaser …
                                    (one per machine;        (answers a question)  (one per program)
                                     states its kinds)
```

**Requirement (R 5.1).** `pip install rapd3` on a machine with only Python gives a working system started by one command. The core requires no MongoDB, Redis, conda, CCTBX, SBGrid or Node. Since 2026-11-30 a pool of more than one machine needs a Redis or Valkey server (ADR 0003). rapd3 may be several pip packages, each installable on its own.

**The packages.** Names are placeholders and match R 5.1.

| Package | Contains | Installed on | Depends on |
|---|---|---|---|
| `rapd3` (core) | Contract, hub, worker, the shared tool runner, the command line, the NXmx header reader, and the built web page | Every machine | FastAPI, Pydantic, SQLAlchemy, uvicorn, httpx, h5py, hdf5plugin, the `redis` client (MIT). SQLite comes with Python. A Redis or Valkey server runs beside the hub only for a pool of more than one machine |
| `rapd3-pipelines` | The wrappers and the first-release pipelines (section 5.2) | Machines that run jobs | `rapd3`. Optionally `mxi` from PyPI. No crystallography program is a pip dependency |
| `rapd3-structure` | The structure-solution tools (section 5.10) | Machines that take those jobs | `rapd3` |
| `rapd3-necat` | The NE-CAT sender that tells the hub when data are ready, the adapter that copies samples and projects from the Authenticator, the copier, and a reference consumer of rapd3's outputs (ADR 0013) | The hub's host at NE-CAT | `rapd3` (which brings the Redis client), and whatever reading the Authenticator needs (section 9.1) |
| `rapd3-mongo` | The writer of the shared record to MongoDB (section 5.3) | The hub's host where a site keeps a shared record | `rapd3`, the MongoDB Python driver |
| `rapd3-agent` | The MCP server and the JSON command line for AI agents | Where an agent connects | `rapd3`, the MCP library RAPD 2's server already uses |
| ~~`rapd3-legacy`~~ | *Dropped 2026-12-02:* RAPD 2's results are not imported (section 5.3) | — | — |

Verified on 2026-11-28 from the PyPI JSON interface (`https://pypi.org/pypi/<name>/json`): FastAPI 0.165.0, Pydantic 2.14.4, uvicorn 0.55.0 and httpx 0.29.0 are pure-Python wheels; pydantic-core 2.50.5, SQLAlchemy 2.1.9 and h5py 3.16.0 publish binary wheels for Linux, macOS and Windows; all are under MIT or BSD licences. FastAPI, SQLAlchemy and uvicorn require Python 3.11 or later, so that is the floor for the core. hdf5plugin 7.1.0 (MIT) is as recorded in R 5.3.2 and was not re-checked. mxi 1.3.4 publishes wheels for Linux x86-64 and ARM64, macOS ARM64 and Windows.

Four points about this split.

- *A machine that only runs jobs installs the same core as the hub.* That keeps "pip install plus one command" to one package name.
- *A finer split is possible without changing the design.* The web page could be its own wheel of static files, and the worker with the runner its own package, with `rapd3` depending on both so that one name still gives a working system. I suggest starting with the fewer packages above and splitting when a reason appears, for example a hub that must run without the page, because each package is one more release to keep in step.
- *The hub does not need the tools installed.* Each worker sends the hub the description of every tool it has (section 5.4), so a new tool appears on the web page when a worker that has it joins. That is what makes "adding a pipeline: one folder of Python, no web-page code, no database change" hold without a hub restart.
- *One repository with several packages* is what I suggest to start with, because the contract changes often at first and every package follows it. The first version of this note left this open and the maintainer has not answered it; it stays in section 9.1. *Decided 2026-12-11 (P 8.1, decision 38):* one repository, laid out as a uv workspace with each package under `packages/` and the site package under `sites/necat/`, under the MIT licence.

### 5.1 Contract

- **Responsibility.** Define the records that cross a boundary, with a version number.
- **Form.** Pydantic models that emit JSON Schema (<https://pydantic.dev/docs/validation/latest/concepts/json_schema/>), with TypeScript types generated from the hub's OpenAPI description by `openapi-typescript` (<https://openapi-ts.dev/introduction>).

**The records.**

| Record | What it holds | Requirement |
|---|---|---|
| Dataset | One snapshot, pair or run: the path of its NXmx master file, the image range, the header values, the session, and the sample, crystal and group it belongs to | R 3.4 |
| Job | A request to run one tool on one dataset or group: the question, the tool, the settings, who or what asked, a priority, an optional job it must wait for, whether it is the site's standard job for that question, an optional deadline, and its outcome | R 3.1, R 11 decisions 1 and 5 |
| Result | What a job produced: the common summary for its question, display blocks, files, and provenance | R 3.4, R 5.2 |
| Decision | One of the fixed set (usable, strategy, resolution, group completeness) derived from a standard job's result, with its basis, confidence, reason, deadline and outcome | R 3.2 |
| Group, membership | A dataset group and each dataset's link to it, with how it joined and its standing | R 3.3 |
| Sample, project | rapd3's copies, with the Authenticator's field names, plus where and when each was copied | R 3.5 |
| Crystal | A crystal within a sample, as reported with the run | R 3.5 |
| Worker | A machine in the pool: the kinds it takes, its programs with versions, cores, GPU, and what it is running | R 11 decision 5 |
| Event | An append-only entry: something changed | R 2 |

**One outcome vocabulary for every job (R 6.2).** `queued`, `running`, `succeeded`, `negative` (the tool ran to the end and the answer is no, for example "could not index"), `failed`, `lost` (the worker stopped reporting) and `cancelled`. Progress is a separate number. RAPD 2's per-pipeline status numbers cannot be counted across pipelines (R 6.2), and more than half of all snapshot jobs end in what this vocabulary calls `negative` (R 6.3), so it has to be a normal outcome and not a kind of failure.

**A common result for each question (R 3.1, R 5.2).** A tool answers one of six questions and returns the summary defined for that question. The receivers read only the summary, so two tools that answer the same question can be shown in one table and judged by one rule.

| Question | Input | Common summary |
|---|---|---|
| `characterise` | One or two snapshots | Lattice, likely symmetry, mosaicity, resolution estimate, spot statistics, and a strategy in fixed fields; or a negative answer with a reason |
| `reduce` | A run | Unit cell; space group with the alternatives considered; resolution limit and the rule that set it; per-shell and overall completeness, multiplicity, I/σ, Rmeas, Rpim, CC½ and the anomalous equivalents; mosaicity or profile width; fraction of spots indexed; the unmerged intensities as a file (R 3.1) |
| `assess` | A reduction result | Twinning, anomalous signal, radiation damage, and unit-cell matches among known structures and common contaminants |
| `combine` | A group's member results | The members used and each one's standing; merged statistics in the `reduce` shape; clusters; completeness and multiplicity against the group's target |
| `solve` | A reduction result and a model | Solved or not, with the scores behind the verdict, and the placed model as a file |
| `fit-ligand` | A reduction result and a solved or reference model | Map and refinement statistics, the list of unmodelled density, and the map files |

Field names for statistics follow PDBx/mmCIF `reflns` and `reflns_shell` where they exist (R 7.5). Program-specific figures such as XDS's ISa are allowed as labelled extras. Besides the summary, a result carries a short list of **display blocks** (a key-value summary, a statistics table, a plot given as a declarative specification, a list of files, a log tail, a 3D-viewer reference). Plotly accepts a plain object (<https://plotly.com/javascript/plotlyjs-function-reference/>), and RAPD 2 already uses Plotly (`docs/ui.md`). With the common summary and blocks, a new tool needs no web-page code.

**Provenance on every result (R 3.4).** A result is not accepted by the hub without all four parts.

1. The request: who or what asked (a rule, a person, an agent), when, with which settings, on which image range of which dataset.
2. The execution: the tool and its version; rapd3's version; every external program actually run, with its version as the program reports it and its exact command line; the machine; start and end times; the outcome.
3. The lineage: the result or results it was built on.
4. The inputs: a path and checksum for each input file that is not a diffraction image, and the master file and image range for those that are.

The tool author does not write this by hand. Section 5.2 says how the shared runner records it.

*Revised 2026-12-02.* The result is specified field by field in `rapd3-result-summary.md`: versioned summary models (`reduce/1` and `fit-ligand/1` in phase 1, the other questions when their first pipeline is built), files by role in one hand-over format each (ADR 0008), partial summaries while a job runs, a fixed set of display blocks, provenance extended with conversions, native files and inputs by job and role, and a record hash on every result entered in a hash-chained ledger (ADR 0007).

**Identifiers.** Verified: the Authenticator's sample and project records hold result ids as MongoDB object ids (`result_ids` in both schema files, R 3.5). Verified on 2026-11-28: such an id is twelve bytes, and MongoDB accepts a 24-character hexadecimal string as one (<https://www.mongodb.com/docs/manual/reference/method/ObjectId/>). Recommendation: the hub gives every result an id of that form, made with Python's standard library. The Authenticator can then store rapd3's result ids unchanged, and old RAPD 2 results keep the ids they have. No part of rapd3 needs MongoDB for this.

**Options not taken.** MXLIMS, a community MX data model whose authority is JSON Schema (<https://raw.githubusercontent.com/rhfogh/mxlims_data_model/main/README.md>), was at version 0.6 with its licence stated two ways when the first version of this note was written. The maintainer has since chosen the Authenticator's schemas for samples and projects (R 11, decision 8), so MXLIMS is something to watch, not to depend on.

### 5.2 Wrappers and pipelines

**Requirements.** Adding a tool is one folder of Python, with no web-page code and no database change (R 5.1). rapd3 must be ready for new tools, the first of which is the default integrator (R 5.2). Several integration tools exist side by side (R 11, decision 1).

**Two layers (decided 2026-11-29, R 11.1 decision 15).**

*A wrapper* knows one crystallography program and nothing else. It holds:

- how to build the program's command line and write any input files it wants;
- how to read what the program writes into plain Python values, preferring files written for machines over printed tables;
- a probe that asks the program its version, and optionally a minimum version;
- the ways the program is known to fail, each turned into a named error;
- what the program can use if present: a number of cores, a GPU.

A wrapper starts its program only through the shared runner, so every call is recorded (see below). It knows nothing about jobs, the hub, the six questions or any other program. It can therefore be called from a notebook or a script, and tested with output recorded from real runs, without data or the program installed. This is the layer RAPD 2 calls a plugin (`src/plugins/`), and what Zocalo means by a wrapper: the only place that knows a program's command line (section 4.1).

*A pipeline* answers one question by using wrappers. Several pipelines can share a wrapper: an XDS wrapper serves both an XDS reduction pipeline and a snapshot pipeline, and a Phaser wrapper serves both `solve` and the cell-match confirmation. A new program means a new wrapper; a new way of answering a question with programs already wrapped means a new pipeline and no new wrapper.

RAPD 2 has both words but does not keep to the split: its mxi pipeline builds and runs the `mxi` commands itself (`src/pipelines/mxi/pipeline.py:262`, `:270`, `:332`), and DIMPLE's runner sits in `src/plugins/ccp4_common.py` among 22 functions for several programs. In rapd3 only a wrapper starts a program.

**What a pipeline is.** A folder with one Python module that declares five things and provides one function. This is the interface of R 5.2.

1. The question it answers, from the six in section 5.1.
2. Its inputs and settings, as a schema. The request form on the web page and the agent's tool definition are generated from it, so the four hand-written copies of each pipeline's inputs in RAPD 2 (section 3.5) become one.
3. The wrappers it uses. The programs it needs and their probes come from those wrappers, so they are declared once.
4. What it can use if present, also taken from its wrappers: a number of cores, a GPU.
5. A `run` function that is given the job and a work directory and returns the common summary for its question, any display blocks, and the files it produced.

A pipeline must not know the hub, the queue, the database, the site, or any cluster software, and must not start a program except through a wrapper.

**How a tool is found.** By a Python entry point when it is installed as a package, or by putting the folder in a tools directory that the worker is pointed at. The first is how installed packages advertise themselves without a central list (R [T1]); the second is what makes "one folder" literally true for a tool under development.

**The shared runner does the rest.** It is part of the core and is the same code whether a worker or the command line starts the tool.

- It creates the work directory, validates the settings against the schema, and calls `run`.
- It gives wrappers the one way to start an external program. That call records the exact command line, the times, the exit code and the program's probed version. This is how provenance (section 5.1) is complete without the tool author doing anything.
- It enforces a time limit, turns an exception or a time-out into a `failed` result with the reason, and validates the returned summary against the contract.
- It can be run by hand: `rapd3 run <tool> --job job.json --workdir DIR`, and `rapd3 describe <tool>` prints the declaration.

This replaces the life-cycle methods that RAPD 2 copies into every pipeline (`check_dependencies` in 14 pipelines, `write_json` in 14, and so on: section 3.5).

**The first tools.** Sizes are lines in the RAPD 2 files named, counted with `wc -l` on 2026-11-28.

| Tool | Question | Programs it runs | Starting point in RAPD 2 | Kind of work |
|---|---|---|---|---|
| `mxi` | `reduce` | mxi | `src/pipelines/mxi/pipeline.py` (940) | New thin wrapper. The expected standard tool at NE-CAT |
| `fastdp` | `reduce` | fast_dp, which runs XDS, Pointless and Aimless | `src/pipelines/fastdp/pipeline.py` (704) | New thin wrapper. The XDS-based second tool |
| `xia2` | `reduce` | xia2 with its DIALS or XDS pipeline | `src/pipelines/xia2/pipeline.py` (829) | New thin wrapper. Third, because xia2 is chosen by 19 to 28 groups a year and DIALS by up to 19 (R 3.6) |
| `index-strategy` | `characterise` | Labelit, Dozor, RADDOSE, BEST, Mosflm | `src/pipelines/index/pipeline.py` (2,068) and the Labelit, BEST, RADDOSE, Mosflm and Dozor plugins (3,751 together) | The one port |
| `assess` | `assess` | xtriage or `mxi triage`; the cell lookup | `src/pipelines/analysis/pipeline.py:488-544`; `src/plugins/pdbquery.py:381-477`, `:664-699` | Part port, part new (radiation damage) |
| `combine-mxi` | `combine` | `mxi combine`, `symmetry`, `scale`, `correlation` | None. RAPD 2's merge does its own clustering (`src/pipelines/merge/pipeline.py:651-657`) | New |
| `solve`, `fit-ligand` | | Phaser; DIMPLE | Section 5.10 | Before cut-over |

*Why mxi first (requirement and inference).* mxi is expected to become the default integrator (R 1). It reads NXmx only, installs with pip, needs no CCTBX, and writes its statistics into its output file, where each step's figures and tables are kept in a `summary` group that `mxi show --summary` prints (verified 2026-11-28: <https://github.com/APS-24ID/mxi>, `docs/output.md` and `docs/commands.md`). The wrapper's work is mapping that summary to the common `reduce` shape. I did not examine the encoding of the summary group.

*Why fast_dp second (inference).* The requirement is that XDS-based reduction is available as a second tool. fast_dp runs the same three programs as RAPD 2's `integrate` (XDS, Pointless, Aimless), is maintained by Diamond, and is at version 2.0 (R 5.3.1). Its README says it must be installed into a CCTBX environment (R 5.3.1), which is acceptable because it is a program the worker finds and not something rapd3 ships. It is the fall-back standard tool if mxi is not ready. What fast_dp may lack is the set of XDS failures that RAPD 2's `integrate` learned to recover from (`src/pipelines/integrate/pipeline.py:1736-1904`). Shadow comparison against RAPD 2 will show whether that matters (section 8.2). If it does, the remedy is a direct XDS tool that carries those recoveries, and that is a contingency, not part of the plan.

*Why index-plus-strategy is ported (inference).* mxi calculates no strategy (R 5.3.7). The first version of this note judged that strategy has no drop-in maintained replacement, with EDNA2 the nearest (section 4.2), and that stands. The port keeps the indexing step and the strategy step separate inside the tool so that a different indexer can be tried later.

*What is not ported.* *Changed 2026-12-24 (ADR 0024):* the maintainer decided to run other integrations beside mxi for comparison, so the methods of RAPD 2's `integrate` and DIALS pipelines are rebuilt as `rapd-integrate` and `dials`, and autoPROC and xia2 have pipelines too. The first version read: RAPD 2's `integrate` (3,056 lines), `mintegrate`, the `merge` pipeline's own clustering, and the wrappers for autoPROC and DIALS. autoPROC and DIALS can be added later as thin tools when someone needs them; the interface is what makes that cheap.

**Judgement is RAPD's, in one place (R 3.1).** The usable-or-not verdict and the resolution estimate are computed from the common summary by one module in the hub, not by each tool. RAPD 2's resolution rule (`src/pipelines/integrate/pipeline.py:2159-2185`) is the starting point. Two tools given the same data are then judged the same way, and changing the standard tool does not change the rule.

**Image headers without CCTBX or dxtbx (R 5.1, R 5.3.2).** This replaces the first version's recommendation to read headers with dxtbx, which pip cannot install (R 5.3.1).

- Both NE-CAT beamlines will write NXmx (R 11, decision 2). The core reads the header fields from the NXmx master file with h5py. The fields are documented in the NXmx definition and by DECTRIS (R [X1], R [H6]).
- Where the beamline already sends the header values with the run record, as NE-CAT's streams do today (`src/control/controller.py:442-482`), the hub stores what it is sent and the file is read only by the tool.
- A small per-beamline data file holds what headers do not contain (flux, beam size, limits). This replaces the 6,158 lines of site detector modules (section 3.5).
- Readers for mini-CBF and other formats are not in the first release. R 5.3.2 sizes them at well under a hundred lines each when another site needs them.
- Not verified: whether Labelit, Mosflm and BEST can read NE-CAT's NXmx snapshots directly. RAPD 2 converts an HDF5 master to CBF first (`src/utils/convert_hdf5_cbf.py:191`). If they cannot, the `index-strategy` tool converts as its first step, and that time comes out of the 30 seconds. Also not verified: which plug-in library XDS would use to read NE-CAT's NXmx files. XDS reads image formats it does not know through an external library named by its `LIB=` parameter (verified 2026-11-28: <https://wiki.uni-konstanz.de/pub/xds/XDS_html_doc/html_doc/xds_parameters.html>).

### 5.3 Hub

- **Responsibility.** Be the one place that knows the state of every job and holds the record.
- **Interface.** HTTP with JSON, described by OpenAPI. For the web page, agents and the command line: read and search the record; create, cancel and re-run jobs; manage groups; mark results; download bundles; subscribe to live events. For workers: upload result files. For site packages: read decisions and report their outcome. *Since 2026-11-30 (ADR 0003)* everything else a worker or site package sends or receives travels on Redis streams: workers take jobs and send claims, progress, results and failures that way, with heartbeat keys; senders signal completed snapshots and runs, and adapters send sample and project copies.
- **Inside (private).** The database, the job queue, the event feed, the planner that decides what runs (section 5.5), the judgement and decision code (section 5.8), sign-in and the access policy.

**The service.** One Python process on FastAPI (0.165.0, MIT), which generates the OpenAPI description from the contract's models and has built-in Server-Sent Events (<https://fastapi.tiangolo.com/features/>; <https://fastapi.tiangolo.com/tutorial/server-sent-events/>). It serves the built web page as static files, so the whole server side is one process and one database file. It validates Auth0 tokens itself through standard OIDC discovery (<https://auth0.com/docs/get-started/applications/configure-applications-with-oidc-discovery>), in line with `docs/adr/0006-sign-in-through-auth0-access-stays-in-rapd.md`. On a personal system with no sign-in service it runs with a single local user.

Reused from RAPD 2: the agent's ops layer is the right shape, with dependencies passed in and a principal on every call. Its access policy (`src/agent/ops/authz.py`, 290 lines), sign-in (`src/agent/ops/sign_in.py`, 426 lines) and audit code move into the hub largely as they are. Keeping the NestJS backend instead would mean a second language holding its own copy of the access policy, which is the situation `docs/adr/0003-agent-enforces-access-control-server-side.md` already records as a problem. Access is enforced once, in the hub, for all four receivers (R 2).

**The store: SQLite by default (requirement R 5.1; the rest is recommendation).**

| Choice | For | Against |
|---|---|---|
| **SQLite** (3.54.1, public domain) | Nothing to install: it comes with Python. JSON functions built in (<https://www.sqlite.org/json1.html>). The whole record is one file. | One writer at a time and same-host only; it must not sit on a network filesystem (<https://www.sqlite.org/wal.html>; <https://www.sqlite.org/useovernet.html>). |
| PostgreSQL (19.0 released 2026-11-19: <https://www.postgresql.org/support/versioning/>) | Many writers; JSONB with indexes; replication and the usual operations tooling. | A server to install and run, which the first ease-of-use target excludes from the default. |
| Keep MongoDB | Results are already documents. | A server to run; no single-file mode; excluded by the same target. |

Recommendation: SQLite is the store everywhere, NE-CAT included, with the database file on the hub host's local disk. The first version of this note recommended PostgreSQL for a beamline and SQLite as a "personal mode". The requirement reverses the default, and on the evidence the reversed default is also enough for NE-CAT:

- Verified on 2026-11-28 (<https://www.sqlite.org/whentouse.html>): SQLite's own guidance describes this arrangement, an application-specific server that is the only program using the database file, and says of it that requests are serialised by the server so concurrency is not an issue. The same page gives "fewer than 100K hits/day" as a conservative figure for sites that work fine on SQLite, and advises a client/server database when many computers would access the same database directly over a network.
- Inference: NE-CAT produces about 80,000 results a year (R 6.2), which is a few hundred jobs on a busy day, each with some tens of writes for heartbeats, events and the result. That is well inside the figure above. No machine but the hub's opens the file, because workers send everything through Redis or HTTP to the hub.

The schema is written against SQLAlchemy 2 (<https://pypi.org/project/SQLAlchemy/>), whose generic JSON column type works on both SQLite and PostgreSQL (<https://docs.sqlalchemy.org/en/21/core/type_basics.html>), and avoids anything only SQLite has. PostgreSQL then remains an option that can be added when a site needs it. I recommend not building or testing it until one does: carrying two back ends from the start was the main cost the first version identified, and no requirement now asks for the second.

**What is in the store.** Relational columns for everything that is searched or joined: sessions, datasets, jobs, results, decisions, groups, memberships, samples, projects, crystals, workers, events. The searchable part of each result's summary (cell, space group, resolution, completeness, sample and project) is kept in columns too, which is what makes "search across all their sessions by sample name, date, group, space group, resolution" (R 3.4) an ordinary query. The full summary, display blocks and provenance are JSON. Files stay on disk and are referenced by path and checksum.

**Signalling.** An `events` table is the source of truth. Browsers read it over Server-Sent Events and resume from the last id they saw: the browser reconnects by itself and sends `Last-Event-ID` (<https://html.spec.whatwg.org/multipage/server-sent-events.html>). Without HTTP/2 a browser allows six connections per domain (<https://developer.mozilla.org/en-US/docs/Web/API/EventSource>), so the page uses one stream per tab. *Revised 2026-11-30 (ADR 0003).* Between rapd3's own processes, messages go through Redis: the hub writes each event to the `events` stream as well as to its table, each worker receives the jobs the hub assigns it on its own stream with a blocking `XREADGROUP` (revised 2026-12-02; before, workers pulled from a stream per kind), and their reports come back on `worker-events`. The messages are specified in `rapd3-redis-signalling.md`. Streams with consumer groups are used, not pub/sub, so a reader that is away catches up from its last acknowledged entry. At NE-CAT a publisher in the site package reads `events` and writes what remote and the collection software listen on. Browsers do not reach Redis; the hub serves them Server-Sent Events from its table. *Before 2026-11-30* Redis was not in the core (ADR 0002) and workers' claim requests waited on HTTP (long polling).

**The shared record (decided 2026-11-29, R 11.1 decisions 16 and 17; the details are recommendation).** The hub's own store stays private and holds the working state. Beside it, rapd3 writes a *shared record*: a permanent database that other systems may read and only rapd3 writes. The maintainer asked for this because a private store alone gives too little permanence and too little interoperability.

- *What goes in.* One document for each session, dataset, dataset group and result, and rapd3's records of projects and samples. A result carries its summary, display blocks, provenance and file references, which is enough for another system to show it without asking the hub. Jobs in progress, leases and heartbeats stay in the hub's store: they are working state, not record.
- *When.* The hub writes a document when the thing it describes changes, for example a result's final write or a group's new summary. Writes go through a queue in the hub's own store and are retried, so an outage of the shared database delays the record but never stops processing. Events still go out live (Signalling, below), so a consumer that only displays can read the shared record for what is done and follow events for what is happening.
- *A version on every record.* Each document carries the kind of record (`result`, `dataset`, `session` and so on) and an integer version for its shape. A change that only adds fields keeps the version; any other change raises it. While a shape changes, rapd3 can write both the old and the new version of a record, so each consumer moves when it is ready. Consumers ignore fields they do not know. The shapes are the contract's models (section 5.1), published as JSON Schema, one file per kind and version.
- *Ids that cross systems.* Every record's id is a MongoDB object id (Identifiers, section 5.1). It is the same id in the hub's store, in the shared record, in events, and in any outside system that keeps it, such as the Authenticator's `result_ids`. rapd3 mints ids for the records it creates. A record from a feed whose ids are object ids, such as the Authenticator, keeps the feed's id as its own (decided 2026-11-29, ADR 0001 as amended); a feed with ids of another form gets new ids, with its own kept beside them.
- *Where.* MongoDB at NE-CAT, as the maintainer suggested. Inference: it fits because results are documents of varied shape, NE-CAT already runs it, and the Authenticator already holds object-id references. Read-only access for outside systems is a database user with only MongoDB's built-in `read` role. The writer is its own package, `rapd3-mongo`, so the core still installs without a MongoDB client (R 5.1) and a personal system has no shared record unless it asks for one. Another site could write the same versioned documents to another database with another writer.
- *Which store is permanent.* The shared record is what is kept for good and backed up. The hub's store can drop finished work once it has been written out. Inference: one owner still holds, because the shared record has exactly one writer. RAPD 2's trouble was many writers and shapes with no version, not MongoDB itself.
- *RAPD 2's results (inference).* Old results can stay in MongoDB and be read as one more shape, marked as RAPD 2's. That makes the converters of route B below optional and shrinks `rapd3-legacy`. *Decided 2026-11-29:* the shared record is a new database, and RAPD 2's results are copied into it unchanged and marked as RAPD 2's shape (`docs/adr/0001-shared-record-beside-a-private-working-store.md`). *Revised 2026-12-02:* RAPD 2's results are not imported; RAPD 2's database is kept read-only with a small viewer, and outside systems look an id up in both (`rapd3-result-summary.md` section 10; ADR 0001 as amended).

**Keeping the existing MongoDB results viewable (settled: they stay viewable).**

| Route | Cost | Leaves running |
|---|---|---|
| A. Freeze RAPD 2's UI, backend and MongoDB read-only at their current address | Almost none now | Angular, NestJS and MongoDB, with their security upkeep, indefinitely |
| B. One-off import into the hub: `mongoexport` writes one JSON document per line (<https://www.mongodb.com/docs/database-tools/mongoexport/>), loaded into a `legacy_results` table and shown with a plain viewer, plus converters to the new contract for the most-used pipelines | A few weeks, mostly the converters | Nothing old |
| C. FerretDB, which speaks MongoDB's wire protocol on top of PostgreSQL (<https://github.com/FerretDB/FerretDB>) | Compatibility gaps (<https://raw.githubusercontent.com/FerretDB/FerretDB/main/website/docs/migration/compatibility.md>), and it brings PostgreSQL | The old backend and UI |
| D. Write a static HTML summary per old result beside the data, as GM/CA does | A rendering script | Nothing, but nothing searchable either |

Recommendation, unchanged: A during the transition, because it is free and RAPD 2 is running anyway. Then B when RAPD 2 is retired, as the separate `rapd3-legacy` package. The importer reads export files, so even this package needs no MongoDB library. Old results keep their ids, which the Authenticator's records already hold. The import must also deal with files: results reference paths on disk and some files are in GridFS (`src/database/mongodb_adapter.py:1588`). How large the old data is, and so how large the SQLite file becomes, is not known (section 9.1). *Revised 2026-12-02:* RAPD 2's results are not imported; RAPD 2's database is kept read-only with a small viewer, and outside systems look an id up in both (`rapd3-result-summary.md` section 10; ADR 0001 as amended). That is route A kept for good; route B and `rapd3-legacy` are dropped.

### 5.4 Worker

*Revised 2026-12-02 (ADR 0006): a worker takes named pipelines, not kinds, and is chosen by rank; it joins with a one-time token from the hub; several workers may share a machine. The phase 1 plan, section 3.2, has the current design; the bullets below keep the earlier wording.*

**Requirements.** A worker finds the crystallography programs on its machine and reports what it can run; missing programs never stop rapd3 starting (R 5.1, target 2). Adding a computer is pip install plus one command with the hub's addresses and the machine's credentials, with no edit to a central file (target 3). A machine states which kinds of job it takes and what it has: programs, cores, GPU (R 11, decision 5). One job per machine (settled).

- **Interface.** *Revised 2026-11-30 (ADR 0003).* Outbound connections only: to the hub's Redis for jobs, reports, heartbeats and cancels, and to the hub over HTTP to upload result files. Its whole configuration is on its own machine: the addresses of the hub and its Redis, the worker's Redis user and password, the kinds of job it takes, optionally a shell snippet that sets up the programs on this machine, and optionally a path prefix if it mounts the storage differently.
- **Joining.** `pip install rapd3 rapd3-pipelines`, then `rapd3 worker --hub URL --redis URL --takes characterise`, with the Redis user and password from the environment or a file. With no `--takes` a worker takes every kind it has tools and programs for, which is right for a laptop.
- **At start.** It finds its tools, runs each tool's program probes, counts its cores, looks for a GPU, and registers all of that with the hub together with each tool's description. A tool whose programs are missing is reported as unavailable with the name of what is missing.
- **Running.** It takes one job at a time from its kinds' streams, runs the tool through the shared runner in its own process group, sends progress events on `worker-events`, renews its heartbeat key every few seconds, uploads the result files and sends the result summary, then acknowledges the job entry. On a message on its control stream it terminates the process group. RAPD 2 already has code and a test for stopping a process tree (`src/testing/test_stop_descendants.py`).
- **Kinds.** The kinds are the six questions of section 5.1. A machine chosen for snapshots is started with `--takes characterise` and is never offered an integration. A machine chosen for mxi is started with `--takes reduce,assess,combine`. Which machine takes structure-solution jobs is the same kind of choice.

Section 6 has the pool's design and the alternatives.

### 5.5 Signal and planner

**Requirements.** rapd3 starts work when the NXmx file is complete and does not use the detector stream (R 11, decision 2). One standard pipeline per site answers the collection software; a group may have extra integrations run automatically; the standard job runs first (decision 1).

The first version put "which pipelines run on what" in the watcher, now the sender. Follow-on jobs are triggered by results, not by the beamline, so the revision splits the two.

**The hub waits for a signal (decided 2026-11-29, R 11.1 decision 11).** It does not watch a beamline, a stream or a directory. One message says that data are ready. A *sender* puts it on the `signals` Redis stream; the command line or a script sends it through the hub's HTTP interface, which puts it on the same stream (revised 2026-11-30, ADR 0003). A sender is a separate program that belongs with rapd3 but is not part of its core; it is site-specific and lives in a site package. Keeping it out of the core is the point: in RAPD 2 the beamline monitors live inside the main code (`src/sites/monitors/`) and the control process both takes their events and decides what runs (`src/control/controller.py:431-739`), which is part of why it became unwieldy (the maintainer's judgement). The signal says: this snapshot (or pair) is complete, or this run is complete, with the master file's path, the header values if it has them, the session, the sample id, and the group name and crystal label if the collection software gave them. The sender decides nothing.

*Later, perhaps: data in progress.* Processing during collection is out for now, not for good (R 11.1 decision 12). The signal operation carries a state. *Revised 2026-12-02:* the states are `anticipated`, `withdrawn`, `started`, `progress`, `complete` and `aborted` (`rapd3-redis-signalling.md` section 3). The hub records all of them and tells the planner, but in phase 1 only `complete`, or `aborted` with enough frames, starts jobs, so a pipeline that can use data in progress needs no change to the core.

- *At NE-CAT:* port the Redis stream consumers, whose design is already sound (`src/sites/monitors/image_monitors/24-ID-E.py:201-343`), and the logic that tells snapshots, pairs and runs apart (`src/control/controller.py:431-739`, `:928-1217`). Run-tracking state is kept in the hub's database, not in memory, so a restart cannot trigger duplicate jobs.
- *Elsewhere:* a directory-watching sender, or no sender at all. `rapd3 process <master file>` on the command line reports the same fact to a local hub (R 3.6: processing from the command line is first release).
- *Not stated by the requirements:* what tells rapd3 that an NXmx file is complete (section 9.1). The design assumes the beamline or the collection software says so, and the sender passes it on. Watching for the file to stop growing is a fall-back, not a plan.

**The planner decides what runs.** It is a small module in the hub that asks planner rules. *Revised 2026-12-01 (ADR 0004):* each rule is a small Python plugin, found like a pipeline, that is told what happened and proposes the jobs to create; the hub creates them. Settings such as a group's chosen extra pipelines stay data. Before that date the rules were to be kept as data. The rules below ship in the core.

| When | The planner creates |
|---|---|
| A snapshot or pair is complete | One `characterise` job with the site's standard tool, marked standard, with a deadline |
| A run is complete | One `reduce` job with the site's standard tool, marked standard, with a deadline. For each extra integration tool the run's group has chosen, one more `reduce` job that waits for the standard job |
| A standard `reduce` job succeeds | One `assess` job. If the run belongs to an open dataset group, one `combine` job for the group, limited by the machines free to run it (ADR 0005, 2026-12-01). Before cut-over: one `solve` job if the project gives something to solve with (section 5.10) |
| A person or agent asks | The job they asked for, with a parent result where it is a re-run |

The project's `processingToggle` switches automatic processing off for that project's samples. That is my reading of the field's name; what the maintainer intends is open (R 9.1, question 16).

Because a job starts only when its file is complete, no job waits on a machine for frames to arrive. In RAPD 2 the integrate job is launched on the first frame and holds its cluster reservation while it waits for the last (`src/pipelines/integrate/pipeline.py:499-517`, `:743-769`). In rapd3 a job's run time is its processing time, which also makes time limits and lost-job detection simple.

### 5.6 Web page

**Requirements (R 2, R 3.4, R 6.1).** One page for the person collecting that answers in order: is this crystal usable, how should I collect it, is the data good, is my group complete, and later does it solve. A view for staff across beamlines and users, with the pool. Search across sessions. Results compared side by side. A result, a group or a session downloaded as one bundle. A diffraction image displayed. Results shown by project. Results pinned or hidden. No Node needed to run it.

| Option | For | Against |
|---|---|---|
| Keep the Angular app and its per-pipeline components | 36,000 lines exist and were just upgraded | One component and nine registry edits per pipeline; tied to socket.io and MongoDB document shapes; conflicts with "no web-page code" for a new tool |
| **Angular, with one renderer for the common summaries and display blocks**, and custom components only where needed (strategy, image display, 3D maps) | The team's skills and the existing viewer components carry over. A new tool needs no page change | The data layer is rewritten against the hub |
| A smaller framework (SvelteKit built to static files, <https://svelte.dev/docs/kit/adapter-static>; or React with Vite) | Less framework to carry | A second rewrite on top of the first, for a team that knows Angular |
| Server-rendered pages with htmx (<https://htmx.org/extensions/sse/>) or a Python-only kit | One language | Interactive plots, the image view and the 3D viewer still need JavaScript; Streamlit's documentation says its sign-in does not do authorisation (<https://docs.streamlit.io/develop/concepts/connections/authentication>) |

Recommendation: the second row, as in the first version. Angular in a pip wheel is proven: TensorBoard ships an Angular front end that way (R 5.3.4). The page is built in CI and included in the `rapd3` wheel; the release build fails if the bundle is missing, the hub shows a plain message if it is absent at run time, and the bundle is stamped with the package version (R 5.3.4).

What the page is made of:

- *One renderer per question*, not per tool: a `characterise` view, a `reduce` view, and so on, each reading the common summary, followed by the tool's display blocks. A comparison table is the same `reduce` summaries in columns, which serves both "compare side by side" and a group's several integrations of one dataset.
- *The session page*: datasets in order, each with its standard result, its other results, and the decisions offered and their outcomes.
- *The group page*: members with their standing, the running summary, earlier summaries, and add or remove.
- *Samples and projects*: read-only views of the copies, with results by project. No project editor (R 11, decision 10).
- *Search*: across the caller's sessions, on the columns of section 5.3.
- *The staff view*: every beamline's current datasets and decisions; the pool with each machine's kinds, programs, state and current job; failed and lost jobs with their reasons.
- *Request forms*: generated from each tool's schema.
- *Bundles*: the hub builds a result, group or session bundle as the result archives, a checksum list and one readable index file. RAPD 2's per-result archive with a `SHA1SUMS` file is the model (`src/sites/site_adapters/necat_remote.py:233-274`, `:672-698`), and the site package keeps copying each result's archive to the group's directory as RAPD 2 does.
- *Image display*: the hub reads one frame from the NXmx data file with h5py and hdf5plugin, scales it down and returns a picture. This works only where the hub's host can see the image storage, which it can at NE-CAT (shared storage, R 11 decision 5). Elsewhere the page says the image is not reachable.

### 5.7 Agent / MCP

- **Requirement (R 2).** Agents get the same record and the same decisions as the other receivers, under the same access rules. Running pipelines on the local machine is kept, through the worker and the command line (R 11, decision 10).
- **Recommendation.** Reuse. `src/agent/` already separates a logic layer from thin MCP and CLI surfaces. In rapd3 the logic layer calls the hub instead of MongoDB and Redis. The RUN tools become "run a tool locally" through the same shared runner the worker uses. The hand-written job builders (`src/agent/ops/command_builders.py`, 447 lines) are replaced by the schemas each tool declares, so the agent's tools never lag the web page.

### 5.8 Decisions for the collection software

**Requirements (R 3.2).** Each result of the site's standard pipeline carries a small fixed set of decisions: usable or not, recommended strategy, resolution estimate, group completeness. Response times can be relied on: there is a stated deadline and a defined answer when it passes. A way for the collection software to report what it did. Decisions are held by rapd3 (R 11, decision 9). Recommended in the requirements and not yet confirmed by the maintainer: a negative answer says why.

**One standard tool per question, per site.** A site setting names the standard tool for `characterise`, `reduce` and `combine`. Only a job marked standard produces decisions for the collection software. Results from other tools on the same dataset are recorded and shown as alternatives. Changing the standard tool, for example from `fastdp` to `mxi`, is a change of that setting.

**How a decision is made.**

1. When the planner creates a standard job it also records the decisions that job owes, each with its deadline.
2. When the result arrives, the judgement module (section 5.2) computes the verdict and resolution estimate from the common summary and writes the decisions as `firm`. A `negative` outcome writes `usable: no` with its reason.
3. A timer in the hub writes `confidence: none`, reason "deadline passed", for any owed decision whose deadline has gone by. The collection software therefore always has an answer at the deadline.
4. If the result arrives after that, its decisions are recorded as late and linked to the ones they follow. Whether the collection software wants to be sent a late answer is for its owner to say (R 9.1, question 2).

**Why a negative answer is negative.** The reasons proposed in the requirements are: nothing there, too weak, several lattices, the tool failed. The `index-strategy` tool has the material to choose among the first three, because Dozor's spot statistics are already computed for every snapshot (`src/pipelines/index/pipeline.py:454-474`). The rules that choose are new and have never been tested against real outcomes, so their accuracy is unknown (inference). The more than 30,000 "could not index" snapshots a year in RAPD 2's record (R 6.3) are the material to tune them on.

**Thresholds.** `usable` is judged against the project's required resolution and expected cell and space group where the project gives them (`required_res`, `unit_cell`, `spacegroup` in the Authenticator's project schema, R 3.5), and against site defaults where it does not.

**Delivery and outcome.** The hub offers decisions two ways: as a stream a client can follow per beamline, and by id. The collection software reports what it did with a decision (accepted, changed with the values used, ignored) to one endpoint, and that is stored on the decision. At NE-CAT the site package can also publish each decision on whatever channel the collection software prefers; RAPD 2's remote adapter publishes summaries on Redis channels today (`src/sites/site_adapters/necat_remote.py:430-522`, `:564-668`). The field list for a strategy, the channel and the deadlines are not settled (R 9.1, question 2). The dormant adapter's field list is the starting point (`src/sites/site_adapters/necat.py:125-249`).

### 5.9 Dataset groups, samples and projects

**Requirements.** A dataset group is first-class, can span sessions, and has a running summary that updates as members arrive (R 3.3). A group comes into being in three ways, in this order of authority: named by the collection software; by a default rule of "same sample"; by a person (R 11, decision 6). rapd3 keeps its own copy of sample and project information with the Authenticator's field names and meanings; an adapter can supply the same at a less integrated site, down to a file or a person (decisions 7 and 8). The crystal within a sample, the groups formed by rule or by hand, and all decisions and results live in rapd3 (decision 9).

**Samples and projects.**

- The hub has `samples` and `projects` tables whose fields are the Authenticator's (R 3.5 lists them), plus three of rapd3's own on each: the source's identifier, which version was copied, and when.
- A *sample adapter* fills them. It is an interface with three implementations: the Authenticator adapter in `rapd3-necat`; a file adapter that reads a sample sheet placed with the data; and the web page's own form for a person. Nothing else in rapd3 knows which is in use.
- rapd3 never writes to the source. A correction made in rapd3 is stored as a correction beside the copied value.
- When a dataset arrives with a sample id the hub asks the adapter for that sample and its project if it does not have the current version. How the Authenticator adapter reads the records, through an interface the Authenticator offers or from its database, was not examined and is open (R 9.1, question 6). I recommend an interface: reading another service's database directly is the shared-database coupling that section 3.1 describes.
- A `crystals` table holds the crystal within a sample, keyed by the sample and the label the collection software sends with the run. If no label is sent there is one crystal per sample.
- The two fields the Authenticator is to gain, a ligand on the sample and an optional group name on the sample, are copied like any others once they exist. Until then the copies simply lack them.

**Groups.**

- A group has a name, an owner group, a kind, the project it belongs to where there is one, an optional target, and an open or closed state. It is not tied to a session, which is what lets it span sessions.
- A project is not tied to a session either (R 11.1 decision 14). Its samples, datasets, groups and results come from every session, and the project page and search gather across all of them. The Authenticator's records already hold a list of session ids on both projects and samples.
- When a run is reported, the hub places it: in the group named with the run if there is one; otherwise in the "same sample" group for its sample, creating it if needed. Each membership records which of the three ways it joined.
- A person can add or remove a member or make a group by hand. Each change is recorded with who made it, and it creates a new summary job.
- The summary is a `combine` result with the list of members it used. Every summary is kept and the newest is the running one. If a `combine` job for a group is already queued when another member arrives, no second job is added; if one is running, one more is queued to follow it.
- In the first release a group's members are the results of the site's standard `reduce` tool. Combining results from different integration programs needs their unmerged intensities in a common form, and mxi's `combine` takes its own or DIALS's files (R 7.2). That is left for later.

**What the design cannot settle.** Whether a sample is identified finely enough for the "same sample" rule (R 9.1, question 5), and who agrees to the Authenticator schema changes (question 4).

### 5.10 Automatic structure solution

**Requirements (R 11, decisions 3 and 4; R 3.6).** Built straight after the core. NE-CAT cuts over only when it exists. It is automatic: started by rapd3 from the project and sample information, and also available on request. What must exist: the test of a reference or predicted model against the data ("it solves" or "it does not"), including the Phaser confirmation of a unit-cell match, and the difference-map step for ligands. It stops there: no model building, full refinement or deposition (R 4). SAD does not hold up cut-over.

**Two tools, in the `rapd3-structure` package.**

| Tool | Question | Programs | Starting point in RAPD 2 |
|---|---|---|---|
| `solve` | `solve` | Phaser | `src/pipelines/mr/pipeline.py` (947 lines); `src/plugins/phaser.py` (559); the model fetch and preparation in `src/plugins/pdbquery.py:292-380`, `:525-616`, `:701` onward |
| `fit-ligand` | `fit-ligand` | DIMPLE | `src/pipelines/dimple/pipeline.py` (722 lines) |

Both are ports of small pipelines into the tool shape. They are not calls to RAPD 2: RAPD 2 is not kept for structure solution after cut-over (decision 4), so an adapter to it would be thrown away.

**What starts them.** The planner, from the project copy (field names from the Authenticator's project schema, R 3.5).

| Condition | Job created |
|---|---|
| A standard `reduce` result is judged usable, the project's `structureSolutionToggle` is on, and the project has reference models (`pdbs`, `upload_ids`) | `solve` with each reference model, with the project's `spacegroup` and `unit_cell` as the expectation |
| The `assess` result lists unit-cell matches among known structures or contaminants | `solve` with each match, which is the Phaser confirmation that RAPD 2 runs inside analysis today (`src/pipelines/analysis/pipeline.py:559-565`) |
| A `solve` job succeeds, or the project has a reference model in the same crystal form, and a ligand is expected (the project's `ligand`, later the sample's) | `fit-ligand` |
| A person or agent asks | The same tools, with the model they name |

**Three design points.**

- *A time limit on every Phaser run.* RAPD 2's has none (`src/plugins/phaser.py:83`), and its long Phaser jobs were recorded as blocking the cluster (`docs/meetings/core-team/2025_07_10.md:21-24`). With one job per machine a search without a limit holds a machine. The runner's time limit applies to every tool; `solve` reports "not solved within the limit" as a `negative` outcome.
- *Routing.* `solve` and `fit-ligand` are kinds like any other. Snapshot machines never take them. Whether they share the integration machines or have their own is a pool-sizing choice (R 9.1, question 1).
- *The result page.* The `solve` and `fit-ligand` views need the 3D viewer, which exists as a component in RAPD 2 (`ui/frontends/libs/mx/src/lib/components/uglymol/`).

**What the design cannot yet do.**

- *A predicted model.* RAPD 2 fetches one from the AlphaFold database by UniProt identifier (`src/pipelines/mr/pipeline.py:457-517`). The Authenticator's project has sequences and reference models but no field for such an identifier (verified absent, R 3.5). Until that is settled the automatic path covers reference models only, and a predicted model is available on request by typing the identifier.
- *"It solves."* No rule or target time has been set (R 9.1, question 14). RAPD 2's Phaser plugin returns the LLG gain and the TFZ score (`src/plugins/phaser.py:448-450`, `:549-551`). I did not trace what rule, if any, RAPD 2 applies to them.

### 5.11 What happens to each pain point

| Pain point | RAPD 2 | rapd3 as proposed |
|---|---|---|
| 1. Daemons and agreements | Redis, MongoDB, control with four threads, launchers, overwatch wrappers, Slurm daemons, backend | Hub with its database file (and a Redis server once there is more than one machine), one worker per machine, and a sender outside the core. A worker is configured with two addresses, its own Redis user and the kinds it takes. |
| 2. Cluster coupling | Launcher submits; pipeline submits again | A tool is a subprocess on one machine. No cluster code in science code. |
| 3. Install on every node | Conda environment, SBGrid, RAPD checkout, site file, secrets | `pip install`, and the programs already on the machine. No site file and no database credentials; a Redis user limited to the worker's own keys. |
| 4. Seeing and recovering | Ten hops, no job record | One row per job with outcome, worker, attempts, times and last heartbeat. A lost job is marked lost. |
| 5. Adding things | 33 files for a pipeline; six files of code for a beamline; a site-file edit and restart for a machine that adds no capacity | One pipeline folder, plus a wrapper if the program is new; one beamline data file and a sender; one command on the new machine |

### 5.12 Each requirement and where the design covers it

| Requirement | Source | Where | State |
|---|---|---|---|
| Core installs with pip; no MongoDB, Redis, conda, CCTBX, SBGrid or Node on one machine; Redis for a pool | R 5.1, target 1; ADR 0003 | 5.0, 5.3, 6.5 | Covered. Dependencies verified as wheels on 2026-11-28; the `redis` client not re-checked |
| Several pip packages, each installable alone | R 5.1 | 5.0 | Covered |
| SQLite as the default store | R 5.1; R 8.2 | 5.3 | Covered |
| Headers read without CCTBX or dxtbx | R 5.3.2 | 5.2 | Covered for NXmx. Other formats later |
| A worker finds programs and reports what it can run | R 5.1, target 2 | 5.4 | Covered |
| Add a computer with one command | R 5.1, target 3 | 5.4, 6.4 | Covered |
| Add a tool as one folder | R 5.1, target 4 | 5.0, 5.2 | Covered |
| Ready for new tools; several answer one question | R 5.2; R 11 decision 1 | 5.1, 5.2 | Covered |
| mxi as default integrator, XDS-based second, strategy from its own tool | R 1; R 5.3.7 | 5.2 | Covered in design. Whether mxi is ready to be the standard is for shadow running to show |
| Jobs start when the file is complete | R 11 decision 2 | 5.5 | Covered, given a completion signal that is not yet defined |
| Feedback at four moments within target times | R 3.1 | 5.5, 6.1 | Designed. The times are not yet shown to be reachable (section 9.2) |
| Machine-readable decisions; one standard tool per site; a deadline with a defined answer; a reason on a negative answer; outcome reported | R 3.2; R 11 decision 1 | 5.8 | Covered on rapd3's side. The exchange needs the collection software's owner |
| Dataset groups with a running summary | R 3.3; R 11 decision 6 | 5.9 | Covered for the standard tool's results. Depends on sample identity |
| Samples and projects in the Authenticator's shapes | R 3.5; R 11 decisions 7 to 9 | 5.9 | Covered. How the Authenticator is read is open |
| Provenance on every result | R 3.4 | 5.1, 5.2 | Covered |
| Search, comparison, bundles, image display, results by project, marking | R 3.4; R 11 decision 10 | 5.3, 5.6 | Covered. Image display needs the hub to see the storage |
| Staff view; pool view | R 2 | 5.6 | Covered |
| Agents | R 2; R 11 decision 10 | 5.7 | Covered |
| Re-integration and re-indexing on request; command line | R 3.6 | 5.5 | Covered |
| A mixed pool routed by kind; the standard job ahead of extras | R 11 decisions 1 and 5 | 5.4, 6.1, 6.4 | Covered |
| Automatic structure solution before cut-over | R 11 decisions 3 and 4 | 5.10 | Covered for reference models. Predicted models wait on an identifier field |
| Radiation-damage analysis | R 3.1 | 5.2 | Not designed: no measure has been chosen (section 9.1) |
| Old MongoDB results stay viewable | Settled | 5.3 | Covered |
| Built alongside RAPD 2; NE-CAT first, simple anywhere | Settled | 8.2, 5.0 | Covered |

---

## 6. The compute pool

### 6.1 What it must do

*Revised 2026-11-28.*

**Settled.** No Slurm. A pool of ordinary computers that link and unlink. One job per machine.

**Requirements (R 11, decisions 1 and 5; R 5.1).**

- The pool is mixed: some machines are chosen for snapshots and some for mxi. A machine joining states which kinds of job it takes and what it has (programs, cores, GPU). Jobs go only to machines that take that kind. Snapshot machines are not given integrations.
- The machines share storage with the beamlines, so image files are read in place.
- The site's standard job for a dataset runs first; a group's extra integrations run after it.
- Adding a machine is pip install plus one command with the hub's addresses and the machine's credentials, with no edit to a central file.
- Each timing target is measured on the actual pool before it is promised to the collection software.

**What follows for the pool (inference).** Jobs are subprocesses lasting from under half a minute to, with a time limit, some tens of minutes. RAPD 2 produces about 80,000 results a year (R 6.2), and rapd3 adds group summaries, extra integrations and structure-solution jobs to that. The pool must provide: routing by kind and by what a machine has; an order within a kind; a job that waits for another; cancellation of a running job; a record of which worker has which job; and recovery when a worker disappears. It must work on one laptop with nothing else installed. Deadlines for the collection software are the hub's business (section 5.8), not the queue's: the queue does not make a job finish sooner.

Routing by kind is what replaces RAPD 2's separate Slurm partition for indexing (`src/sites/cluster/necat.py:65-92`). It removes one cause of a late snapshot answer, a snapshot queued behind integrations. It does not remove the others: a machine of the right kind may still be busy, and the programs take the time they take.

XDS on one machine is the default supported mode: with `CLUSTER_NODES` unset it runs on the local node, and since 2017 `xds_par` divides the cores into jobs by itself (<https://wiki.uni-konstanz.de/pub/xds/XDS_html_doc/html_doc/xds_parameters.html>; <https://wiki.uni-konstanz.de/xds/index.php/Performance>).

### 6.2 Candidates

For each: what a worker needs, how a machine joins and leaves, what happens to a running job when the worker dies, how state is seen, and what a laptop needs. "Docs silent" means I could not find a statement.

**A. A jobs table in PostgreSQL, claimed with `SKIP LOCKED`.** The PostgreSQL manual says of `SKIP LOCKED` that it gives an inconsistent view and is not for general use, but that it can be used "to avoid lock contention with multiple consumers accessing a queue-like table" (<https://www.postgresql.org/docs/current/sql-select.html>). This is a pattern, not a product. Three libraries build on it in Python.

- **Procrastinate** 3.12.0 (2026-11-19), MIT; the README says it is looking for additional maintainers (<https://pypi.org/project/procrastinate/>; <https://github.com/procrastinate-org/procrastinate>). *Worker:* `pip install` plus the task code, and a connection to PostgreSQL. *Join:* start the worker; no registration. *Dead worker:* not recovered automatically. Jobs stay in `doing`; the user must add a periodic task that finds stalled jobs by worker heartbeat (10-second beat, 30-second stall) and retries them (<https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html>). *State:* plain tables with status, priority, queue and `worker_id` (<https://raw.githubusercontent.com/procrastinate-org/procrastinate/main/procrastinate/sql/schema.sql>). *Cancel:* a running job must poll for the abort request itself (<https://procrastinate.readthedocs.io/en/stable/howto/advanced/cancellation.html>). *Laptop:* needs PostgreSQL; the in-memory mode is for tests only.
- **PGQueuer** 2.2.0 (2026-11-27), MIT; version 2.0.0 came out three weeks earlier (<https://pypi.org/project/pgqueuer/>; <https://github.com/janbjorge/pgqueuer/releases>). *Dead worker:* recovered automatically. A job whose heartbeat is older than `heartbeat_timeout` (default 30 seconds) is picked up by the next worker and starts again (<https://janbjorge.github.io/pgqueuer/guides/heartbeat/>; <https://janbjorge.github.io/pgqueuer/guides/reliability/>). The same page advises setting that time-out above the longest job's run time, which would delay recovery of an hour-long job by an hour; how the two statements fit needs a test. Handlers must be `async` (<https://janbjorge.github.io/pgqueuer/getting-started/core-concepts/>). A worker that loses its database connection exits and needs a supervisor (<https://janbjorge.github.io/pgqueuer/guides/deployment/>). It has a terminal and a web dashboard (<https://janbjorge.github.io/pgqueuer/integrations/web-dashboard/>). *Laptop:* needs PostgreSQL.
- **Chancy** 0.26.0 (2026-10-14), MIT, classified beta (<https://pypi.org/project/chancy/>). The closest in features: every worker carries tags (host name, architecture, operating system and custom ones) and a queue runs only on workers with matching tags (<https://tkte.ch/chancy/chancy.worker.html>). *Dead worker:* a recovery plug-in, on by default, polls every 60 seconds and returns abandoned jobs to pending (<https://tkte.ch/chancy/chancy.plugins.recovery.html>). Built-in dashboard. *Laptop:* needs PostgreSQL.

For TypeScript, pg-boss retries a job that has been active longer than `expireInSeconds` (15 minutes by default) or that misses an optional heartbeat (<https://pgboss.io/api/jobs>), and Graphile Worker keeps a dead worker's jobs locked for at least four hours (<https://worker.graphile.org/docs/error-handling>).

**B. The same idea on SQLite.** Sound on one host, unsound as a file shared between machines (<https://www.sqlite.org/useovernet.html>). Huey's SQLite backend needs only the standard library (<https://huey.readthedocs.io/en/latest/api.html>), but Huey loses a task that is running when its consumer dies (<https://huey.readthedocs.io/en/latest/guide.html>).

**C. Redis-based task queues.**

- **RQ** 3.0.0 (2026-10-28), BSD-2-Clause (<https://pypi.org/project/rq/>). Runs each job in a child process, which suits subprocess jobs. *Join:* start a worker; it registers itself in Redis. *Dead worker:* the job is moved to a failed registry and not retried; timing is not documented (<https://python-rq.org/docs/results/>). *State:* `rq info` and a separate dashboard (<https://python-rq.org/docs/monitoring/>). No numeric priority, only queue order (<https://python-rq.org/docs/workers/>). *Laptop:* needs a Redis server (<https://python-rq.org/docs/>).
- **Celery** 5.7.0, BSD-3-Clause. By default a started task is not re-run if its worker dies; with late acknowledgement on Redis it is redelivered only after a one-hour visibility time-out (<https://docs.celeryq.dev/en/stable/userguide/tasks.html>; <https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html>).
- **Dramatiq** 2.2.1, LGPLv3+. Redelivers a dead worker's messages (<https://dramatiq.io/advanced.html>), but its time limits cannot interrupt system calls and I found no user-facing cancel (<https://dramatiq.io/reference.html>).
- **arq** states that it is in maintenance-only mode (<https://github.com/python-arq/arq>).

**D. NATS JetStream.** A message is redelivered when its acknowledgement time-out lapses (30 seconds by default), and the documentation notes that the server cannot tell a crashed worker from a slow one, so a long job must keep sending in-progress acknowledgements (<https://docs.nats.io/learn/jetstream/worker-pool>; <https://docs.nats.io/learn/jetstream/acknowledgment>). It has no per-message priority and no job record; those would have to be built.

**E. Dask distributed and Ray.** Both lose the queue when the central process restarts: Dask has no persistence for scheduler state (<https://distributed.dask.org/en/stable/resilience.html>), and Ray's control store is in memory unless backed by external Redis, which is supported only on Kubernetes (<https://docs.ray.io/en/latest/ray-core/fault_tolerance/gcs.html>). Ray multi-node clusters are supported on Linux only (<https://docs.ray.io/en/latest/cluster/getting-started.html>).

**F. Prefect 3** (3.9.5, Apache-2.0). One server process with SQLite by default and PostgreSQL recommended for production (<https://www.prefect.io/docs/v3/concepts/server>). *Worker:* `pip install prefect` and `prefect worker start`; it polls every 15 seconds and is marked offline after 90 seconds (<https://www.prefect.io/docs/v3/concepts/workers>). *Dead worker:* self-hosted users must write their own automation to mark a silent run as crashed, and no automatic re-run is described (<https://www.prefect.io/docs/v3/advanced/detect-zombie-flows>). Good web UI. *Laptop:* server plus worker, nothing else.

**G. Temporal** (server 1.32.2, MIT). Four services plus a database, and SQLite is supported for development and testing only (<https://docs.temporal.io/temporal-service/temporal-server>; <https://docs.temporal.io/temporal-service/persistence>). The server does not detect a crashed worker; recovery is by activity time-outs and heartbeats (<https://docs.temporal.io/encyclopedia/detecting-activity-failures>).

**H. HTCondor** (26.0.1 LTS, 2026-11-12, Apache-2.0: <https://htcondor.readthedocs.io/en/latest/version-history/lts-versions-26-0.html>). *Central:* a central manager and an access point that holds the queue. *Worker:* the HTCondor package running its execute daemons. *Join:* on Linux, one installer command with the pool password and the manager's name; the worker needs only outbound connections (<https://htcondor.readthedocs.io/en/latest/getting-htcondor/admin-quick-start.html>). macOS is a manual install not covered by that tool (<https://htcondor.readthedocs.io/en/latest/getting-htcondor/install-macos-as-root.html>). *Dead worker:* the access point tries to reconnect for the job's lease, 40 minutes by default, then the job starts again from the beginning elsewhere (<https://htcondor.readthedocs.io/en/latest/users-manual/special-environment-considerations.html>). *Queue survives restart:* yes, through a transaction log (<https://htcondor.readthedocs.io/en/latest/admin-manual/configuration/schedd.html>). *State:* `condor_q`, `condor_status` and a per-job event log; no web dashboard described. *Laptop:* a one-command single-machine pool on Linux (<https://htcondor.readthedocs.io/en/latest/getting-htcondor/install-linux-as-root.html>).

**I. Nomad** (2.1.1, 2026-10-29). One binary for server and client, with a web UI (<https://developer.hashicorp.com/nomad/docs/what-is-nomad>). *Dead worker:* a client that misses its heartbeat is marked down within tens of seconds and its work is replaced (<https://developer.hashicorp.com/nomad/docs/configuration/server>). Its licence is the Business Source License 1.1, which permits internal production use and converts to MPL 2.0 four years after each release (<https://github.com/hashicorp/nomad/blob/main/LICENSE>). Its documentation gives two different accounts of whether job priority orders pending batch jobs (<https://developer.hashicorp.com/nomad/docs/job-specification/job>; <https://developer.hashicorp.com/nomad/docs/concepts/scheduling/how-scheduling-works>).

**J. HyperQueue** (0.27.0, MIT). A single binary: `hq server start`, then `hq worker start` on each machine. A task on a crashed worker is rescheduled, and it has priority, cancellation and a dashboard (<https://it4innovations.github.io/hyperqueue/stable/jobs/failure/>; <https://it4innovations.github.io/hyperqueue/stable/jobs/jobs/>). Prebuilt binaries are Linux only (<https://it4innovations.github.io/hyperqueue/stable/installation/>), and jobs survive a server restart only with a journal option (<https://it4innovations.github.io/hyperqueue/stable/deployment/server/>).

### 6.3 Comparison

| Candidate | Central service | On each worker | Running job when worker dies | Queue survives restart | One laptop | Fit (inference) |
|---|---|---|---|---|---|---|
| **Own jobs table behind the hub** | Hub with SQLite (PostgreSQL optional) | Worker program, address, token, the kinds it takes | Lease expires, job marked lost, re-queued or failed by policy | Yes | Hub + worker, SQLite | Recommended |
| Chancy | PostgreSQL | Python + database credentials | Returned to pending within about 90–150 s | Yes | Needs PostgreSQL | Best library fit; beta |
| Procrastinate | PostgreSQL | Python + database credentials | Stuck until your own periodic task retries it | Yes | Needs PostgreSQL | Mature; recovery is yours to write |
| PGQueuer | PostgreSQL | Python + database credentials | Re-picked after heartbeat time-out | Yes | Needs PostgreSQL | Fast-moving; async-only |
| RQ | Redis | Python + Redis access | Marked failed, not retried | In Redis | Needs Redis | Simple; state is outside the results database |
| Prefect | Server + SQLite/PostgreSQL | Python | Do-it-yourself | Yes | Yes | A workflow tool, more than is needed |
| HTCondor | Manager + access point | HTCondor daemons | Restarts elsewhere after lease | Yes | Linux yes | Best real batch system; macOS awkward |
| Nomad | 1–3 servers | Same binary | Replaced in tens of seconds | Log on disk | `-dev` mode | Light, but source-available licence |
| HyperQueue | `hq server` | `hq` binary | Rescheduled | With journal | Linux only | Elegant; no macOS |
| Dask, Ray | Scheduler / head | Python | Re-run | **No** | Yes | Not a durable queue |
| Temporal | 4 services + database | Own SDK worker | Via time-outs | Yes | Dev binary | Too heavy |
| NATS JetStream | `nats-server` | Own loop | Redelivered on ack time-out | Yes | One server | A transport; job state still to build |

### 6.4 Recommendation

*Revised 2026-12-02: routing is by named pipeline, programs and versions, storage location and minimum priority, with rank choosing among qualifying workers and a hold for urgent jobs (ADR 0006); "kind" below should be read as "pipeline".* *Revised 2026-11-28 for SQLite as the default store, routing by kind, and the standard job ahead of a group's extras. Revised 2026-11-30: workers reach the hub through Redis streams, not HTTP (ADR 0003). The jobs table, the qualifying rules, priorities, leases and the sweep are unchanged; what changes is how a job reaches a worker and how its reports come back.*

**Recommendation: own the jobs table, inside the hub, and hand jobs to workers through Redis.**

*How it works.* The hub keeps a `jobs` table. Each row has an outcome, the kind of job, the tool, a priority, an optional job it must wait for, the worker holding it, an attempt count and a lease expiry. When a worker reports that it is idle, the hub picks the most important job that qualifies for that worker and puts it on the worker's own Redis stream; it marks the row claimed when the worker's claim message arrives (revised 2026-12-02, `rapd3-redis-signalling.md` section 6; before, jobs went on a stream for each kind and label and idle workers pulled from them). A job qualifies for a worker when all of these hold:

- its kind is one the worker takes;
- the worker has the tool and every program the tool needs;
- it needs a GPU only if the worker has one;
- the job it waits for, if any, has finished, whatever its outcome.

Among qualifying jobs the order is priority, then age. Heartbeats (an expiring Redis key per worker) extend the lease. A periodic sweep in the hub marks a job whose lease has expired and whose stream entry is still pending as `lost` and, according to that tool's policy, queues it once more or fails it with the reason shown.

On SQLite the claim is an ordinary transaction, and it is safe because the hub is the only program that opens the database file. If PostgreSQL is added later, the same claim uses `FOR UPDATE SKIP LOCKED`, which the PostgreSQL manual describes for exactly this purpose (section 6.2, A).

*Priorities (a starting point, to be tuned on the real pool).* Standard jobs that owe a decision come first. Jobs a person is waiting for come next: re-integration on request is about 2,000 jobs a year and is the most used request (R 6.3). Automatic follow-on jobs come after those. A group's extra integrations are held back by waiting for the standard job, not by priority, so "the standard job runs first" is a rule and not a tendency.

*Why not a library (inference).* All three PostgreSQL libraries of section 6.2 run a Python function inside their own worker and need the task code and database credentials on every machine. None works without PostgreSQL, which the first ease-of-use target now excludes from the default install. RAPD's jobs are subprocesses whose state must be visible to users in the same place as their results, whose cancellation means killing a process tree, and whose routing depends on kind and on installed programs. The requirements research reached the same conclusion from the other side: no pip-only library offers "a worker on another machine joins with an address and a token" without bringing a separate service (R 5.3.8). Meanwhile the job record is RAPD's central object, the one RAPD 2 never had (section 3.4), and at a few hundred jobs on a busy day the queue logic is a few hundred lines.

*Why messages and not direct database access (inference).* A worker then holds no database credentials and needs no site file (pain point 3), only a Redis user limited by ACL to its own keys. And it is the only arrangement in which SQLite is a legitimate store for a pool of machines. *Before 2026-11-30* this paragraph argued for HTTP; with Redis, a machine behind a firewall or at another institution must reach Redis as well as the hub, over TLS.

*The pattern the HTTP design followed (before 2026-11-30).* GitLab Runner requests jobs from the server with `POST /api/v4/jobs/request` using a token obtained at registration (<https://docs.gitlab.com/runner/>), and NE-CAT has such runners on Linux and macOS (`docs/ci_runners.md:12-41`).

*What it costs.* The lease logic must be right, so it needs tests that kill workers on purpose: kill the worker process, kill the machine's network, restart the hub mid-job, restart Redis mid-job, cancel mid-job. This is the part of rapd3 that deserves the most careful testing.

*Joining and leaving.* Join: `pip install`, then run the worker with the addresses of the hub and its Redis, its Redis user and the kinds it takes (section 5.4), ideally as a systemd service so that the operating system stops the job's processes with it. Leave gracefully: a drain command lets the current job finish and takes no more. Leave abruptly: the lease expires and the job is handled as above. The pool view on the web page shows every machine, the kinds it takes, what it has and what it is running.

*The hub is one process on one host.* If it stops, no new jobs start and no decisions go out until it is back, as with `rapd.control` today. What changes is that nothing is lost: jobs, leases and owed decisions are rows in the database, so a restarted hub carries on, and running workers keep their jobs while their reports wait in Redis until the hub reads them again. For that to work the sweep must wait one lease period after a restart before it marks any job lost.

*Fallbacks.* If NE-CAT later needs fair-share between groups, reservations or accounting, HTCondor is the batch system to put behind the same worker interface. The first version also named Chancy as the library to evaluate if the maintainer would rather not own queue code. It needs PostgreSQL everywhere and credentials on workers, so it no longer fits the default install.

### 6.5 Getting the software a job needs onto a worker

**Licences decide the design (verified).**

| Software | Free to use | May it be redistributed, for example in a shared image? |
|---|---|---|
| DIALS, xia2, dxtbx, cctbx | Yes, BSD-style | Yes; all are on conda-forge (<https://dials.github.io/license.html>; <https://anaconda.org/conda-forge/cctbx-base>) |
| fast_dp, DIMPLE (the scripts) | Apache-2.0 | Yes, but they call XDS and CCP4 |
| RADDOSE-3D | AGPL-3.0 | Yes, under AGPL (<https://github.com/GarmanGroup/RADDOSE-3D>) |
| XDS | Free to academics without time limit; commercial users subscribe. Distributed by DECTRIS. No licence file. | The terms are non-transferable and forbid sublicensing or lending; containers are not mentioned (<https://dectris.com/en/detectors/XDS/>; <https://download.dectris.cloud/xds/help/terms-of-use.html>) |
| CCP4 applications, including Aimless and Pointless | Free to academics who sign the licence | No: applications may not be distributed to or shared with third parties (<https://www.ccp4.ac.uk/licensing/CCP4_Academic_Software_Licence_UKRI_July_2021.pdf>) |
| Phaser | Academic licence | Separate academic-only terms (<https://www.ccp4.ac.uk/licensing/third_party_licences.html>) |
| Phenix and Labelit | Free for non-profit work | No distribution to third parties (<https://phenix-online.org/phenixwebsite_static/mainsite/files/license/LICENSE>) |
| autoPROC | Free to academics, yearly key | No copying or transfer (<https://www.globalphasing.com/autoproc/manual/installation/common/production_academic_licence.html>) |
| BEST | Free to non-profit labs after registration with EMBL | Could not confirm from EMBL's own text (<https://sbgrid.org/software/titles/best>) |
| SBGrid | Consortium members only | Its own documented container pattern keeps the software on the host and bind-mounts it (<https://docs.sbgrid.org/usage/apptainer/>) |

One change since RAPD 2 was designed: XDS executables no longer expire each year. DECTRIS states there is no time limitation, and the XDS wiki confirms it for the latest builds (<https://dectris.com/en/detectors/XDS/>; <https://wiki.uni-konstanz.de/xds/index.php/Installation>).

Inference: only RAPD's own code and the DIALS family could lawfully be shipped as one thing, and pip cannot install the DIALS family (R 5.3.1). So rapd3 ships its own code only, and every engine must already be on the machine under that institution's licence.

**Mechanisms (verified).**

- **pixi** (0.85.0, BSD-3-Clause) keeps one lock file holding the exact package set for several platforms, including Linux x86-64 and macOS arm64 together, with conda and PyPI packages (<https://pixi.prefix.dev/latest/workspace/multi_platform_configuration/>). conda-lock does the per-platform locking without the task runner (<https://github.com/conda/conda-lock>).
- **Apptainer** (1.5.5, BSD-3-Clause) runs containers as the invoking user with no daemon, and binds host directories into the container (<https://apptainer.org/docs/user/latest/security.html>; <https://apptainer.org/docs/user/latest/bind_paths_and_mounts.html>). It does not run natively on macOS (<https://apptainer.org/docs/admin/latest/installation.html>).
- **Docker** normally needs a root daemon; rootless mode has extra requirements (<https://docs.docker.com/engine/security/rootless/>).
- **A shared software tree** over NFS is what an SBGrid site installation is (<https://docs.sbgrid.org/installation/installing_sbgrid/>).

**Recommendation (revised 2026-11-28).** The first version proposed one pixi-locked environment holding rapd3 with DIALS, xia2, dxtbx and fast_dp. None of those can be installed with pip (R 5.3.1), and the first ease-of-use target requires the core to need no conda. The revised arrangement has two layers and rapd3 ships only the first.

1. *rapd3 itself, from PyPI.* The core and the tool packages are pure Python with wheel-only dependencies (section 5.0). mxi can be installed the same way by whoever wants it. A note for the maintainer to check, not legal advice: mxi's PyPI record declares a licence expression that includes GPL-2.0-or-later (read 2026-11-28), which R 5.3.1 attributes to the released builds linking FFTW. rapd3 runs mxi as a separate program and does not redistribute it.
2. *Every other program, found on the machine.* XDS, CCP4, Phaser, Labelit, BEST, DIALS, xia2, fast_dp and autoPROC are installed by the site under its own licences, by whatever means it uses: SBGrid, environment modules, the DIALS installer, a conda environment. The worker's configuration may name a set-up snippet that puts them on the path. At start the worker runs each tool's probes and reports what it found, with versions. The hub sends a job only to a worker that has what the job needs, and a tool whose programs are missing is shown as unavailable with the reason. A machine with nothing but Python and mxi is still a useful worker.

pixi and conda-lock remain good ways for a site to put the same DIALS, xia2 and fast_dp on several workers. That is the site's choice of tooling, not part of rapd3. Containers are likewise an option for Linux sites that want them, following SBGrid's bind-mount pattern; they are not needed and they exclude the macOS machines.

Inference: reporting versions is not a nicety. autoPROC's release notes name XDS builds that give poor results (<https://www.globalphasing.com/autoproc/ReleaseNotes/ReleaseNotes-autoPROC_snapshot_20260424.txt>), and CCP4 9 bundles its own DIALS 3.29 (<https://www.ccp4.ac.uk/licensing/third_party_licences.html>), so two machines with "the same" software can differ. The probed versions are also what each result's provenance records (section 5.1).

**Data.** At NE-CAT the compute machines share storage with the beamlines, so workers read image files in place and write work directories to the same storage (R 11, decision 5). A per-worker path prefix covers machines that mount storage differently, which is what the storage-tier setting in `src/sites/sources/24-ID-E.yaml` does today. On a laptop the paths are local. Whether a worker with no shared filesystem should be supported (results uploaded through the hub) is an open question (section 9.1).

---

## 7. The reuse range, reconsidered

*Rewritten 2026-11-28.* The first version set out four whole-system options, from least to most reuse of RAPD 2, and recommended option B. This section tests each against the requirements, states a fifth option that the requirements point to, and then answers three questions plainly: whether porting `integrate` still makes sense, what of RAPD 2 is worth carrying over, and what is not. The effort figures are in section 8.3.

### 7.1 The first version's options against the requirements

**Option 0: adopt a facility stack.** ISPyB with SynchWeb for storage and display, Zocalo for orchestration, and only RAPD's pipelines kept. It replaces one set of daemons with a larger one (MariaDB with 205 tables, a broker, PHP, Slurm's REST interface). *Still not recommended, and now also excluded:* it cannot be installed with pip on a machine that has only Python (R 5.1).

**Option A: build from nothing, as a thin layer on maintained tools.** A new platform; pipelines as thin wrappers only (xia2, fast_dp, autoPROC, DIMPLE, Phaser); headers from dxtbx. As written it gave up RAPD's index-plus-strategy pipeline and its analysis step. *Against the requirements:* a strategy from snapshots is the first row of the first-release feedback (R 3.1), so it cannot be given up; and dxtbx cannot be a dependency (R 5.3.1). Its platform, and its principle of handing science upkeep to the teams that maintain the programs, are right.

**Option B: new platform, RAPD 2's science first called, then ported (the first version's recommendation).** The same platform; pipelines in three steps: thin wrappers for maintained tools, then RAPD 2's own pipelines run as outside programs through their command lines, then ports one at a time starting with index and integrate. *Against the requirements:*

- Step 2 fails the ease-of-use targets. A worker that runs `rapd.integrate` or `rapd.mr` needs the whole RAPD 2 installation: a conda environment with CCTBX, SBGrid, and a site definition (section 3.3). That is the opposite of "pip install plus one command" (R 5.1), and R 8.2 accepts it only as a transitional arrangement on NE-CAT's own machines.
- Step 2 no longer buys what it was for. Its purpose was scientific parity from the first day of shadow running and a comparison harness. Both are available without it: RAPD 2 keeps running in production during shadow running, so its own result for every dataset is already in its database to compare against (section 8.2).
- Step 2 would be thrown away twice over. The integrator is changing to mxi, and RAPD 2 is not kept for structure solution after cut-over (R 11, decision 4), so adapters to `rapd.integrate` and `rapd.mr` would both be discarded.
- "Port index and integrate first, because they are RAPD's distinctive science" rested on a mistaken reading of the code (section 4.8).

**Option C: new launch path, most of RAPD 2 kept.** Pipelines, plugins, the Angular UI, the NestJS backend and MongoDB kept; only the launch path replaced. *Excluded:* it keeps MongoDB, Redis, conda and a Node-built frontend, each of which the first ease-of-use target rules out, and it leaves the cost of adding a pipeline untouched.

### 7.2 Option D: new platform, thin tools, one port, judgement carried over (recommended)

- **What is built new.** The platform of section 5: contract, hub, worker, runner, wrappers, web page, the sender, and the records RAPD 2 never had (decisions, dataset groups, sample and project copies, provenance).
- **Tools.** Thin wrappers on maintained programs for everything that has one: mxi and fast_dp for `reduce`, xia2 as a third, `mxi` for `combine`, Phaser for `solve`, DIMPLE for `fit-ligand`. One real port: index-plus-strategy for `characterise`. One part-port: `assess`.
- **What is carried over from RAPD 2.** Section 7.4.
- **What RAPD 2 is used for.** The reference. It runs in production until cut-over, and every dataset rapd3 shadows already has a RAPD 2 result to compare with.
- **Buys.** Every pain point of section 3 is addressed at once, with no period in which workers need a RAPD 2 install. The ease-of-use targets hold from the first milestone. No code is written to be thrown away. The largest single port of the first version, `integrate`, is not done.
- **Gives up.** RAPD 2's hand-tuned XDS recovery behaviour, unless shadow comparison shows that fast_dp needs it (section 5.2). The custom Angular result pages. Day-one parity for pipelines that are not yet wrapped: until `solve` and `fit-ligand` exist, requests for them go to RAPD 2, which is why cut-over waits for them.
- **Risks.** mxi is eight weeks old with 19 production results at NE-CAT (R 5.3.7); the fall-back is that `fastdp` is the standard tool until mxi has earned it, which costs the 2-minute target (section 9.2). The index-plus-strategy port is where the schedule is most likely to slip, because it is the largest piece of old code to move and its target, 30 seconds, has no margin today (R 6.3).

### 7.3 Does porting RAPD 2's `integrate` still make sense?

**No.** The reasons, in order of weight:

1. The default integrator is expected to be mxi, which does in one program what `integrate` orchestrates across XDS, Pointless and Aimless. `integrate` is 3,056 lines; RAPD 2's own mxi pipeline is 940, including the life-cycle code that every RAPD 2 pipeline carries and the shared runner replaces.
2. The feature that made `integrate` look distinctive, integration during collection, does not run at NE-CAT (`src/pipelines/integrate/pipeline.py:469-517`) and is no longer a requirement (R 11, decision 2).
3. Much of `integrate` exists to cope with RAPD 2's own surroundings: waiting for frames (`:743-769`), the cluster switch (`:254-297`), and XDS input built from per-site templates (`src/sites/detectors/necat_dectris_eiger2_16m.py:71-95`). None of that survives into rapd3.
4. The requirement for XDS-based reduction as a second tool is met more cheaply by a maintained program that already drives XDS (section 5.2).

What is worth taking from `integrate` is knowledge, not code: the resolution rule (`:2159-2185`), which becomes the judgement module; and the list of XDS failures it recovers from (`:1736-1904`), which becomes test cases and the checklist against which fast_dp is judged.

### 7.4 What of RAPD 2 is still worth carrying over

| From RAPD 2 | Where | Becomes in rapd3 |
|---|---|---|
| Index-plus-strategy: Labelit, Dozor, RADDOSE, BEST, Mosflm fallback | `src/pipelines/index/pipeline.py` (2,068 lines); `src/plugins/labelit.py`, `best.py`, `raddose.py`, `mosflm.py`, `dozor.py` | The `index-strategy` tool. The one port |
| The resolution rule and the catalogue of XDS failures | `src/pipelines/integrate/pipeline.py:2159-2185`, `:1736-1904` | The judgement module; test cases |
| The step sequence of the mxi pipeline | `src/pipelines/mxi/pipeline.py` | The starting point for the `mxi` tool |
| Unit-cell search of the PDB; the contaminant list; model download and preparation; the AlphaFold fetch | `src/plugins/pdbquery.py:381-477`, `:664-699`, `:292-380`, `:525-616`, `:701` onward | Parts of `assess` and `solve` |
| Molecular replacement and the DIMPLE wrapper | `src/pipelines/mr/pipeline.py`; `src/plugins/phaser.py`; `src/pipelines/dimple/pipeline.py` | The `solve` and `fit-ligand` tools |
| The NE-CAT stream consumers and the snapshot, pair and run logic | `src/sites/monitors/image_monitors/24-ID-E.py:201-343`; `src/control/controller.py:431-739`, `:928-1217` | The NE-CAT sender |
| What is published to the remote-access system, and the dormant strategy fields | `src/sites/site_adapters/necat_remote.py:430-522`, `:564-668`; `src/sites/site_adapters/necat.py:125-249` | The starting field lists for decisions |
| The per-result archive with checksums, copied to the group's directory | `src/sites/site_adapters/necat_remote.py:233-274`, `:672-698` | Bundles |
| The agent layer: ops design, access policy, sign-in, audit, `rapd-connect` | `src/agent/ops/authz.py`, `sign_in.py`; `src/agent/connect.py`; `docs/adr/0003-…`, `0006-…` | The hub's access and sign-in; the agent package |
| Stopping a process tree | `src/testing/test_stop_descendants.py` | The worker's cancel |
| Viewer components: the 3D map viewer, Plotly plots | `ui/frontends/libs/mx/src/lib/components/uglymol/` | Custom views in the web page |
| The "run a command in a directory, collect a result file" contract of the agent's RUN tools | `src/agent/ops/run.py:1-22`, `:209`, `:297` | The pattern for the shared runner |
| CI runners and test datasets | `docs/ci_runners.md`; `.gitlab-ci.yml` | Functional tests for the tools, once NXmx test data exist |

**Not carried over.** `rapd.control`, the launcher and its adapters, the cluster adapters, the site files, the database adapters, the Redis queues; `integrate`, `mintegrate` and the `merge` pipeline's own clustering; the fifteen site detector modules; the per-pipeline Angular pages and the NestJS backend; the generators.

### 7.5 Side by side

| | A: thin from nothing | B: science called, then ported | C: keep most | D: thin tools, one port (recommended) |
|---|---|---|---|---|
| Installs with pip, nothing else (R 5.1) | No: dxtbx | No, while RAPD 2 pipelines are called | No | Yes |
| Daemons and settings (pain point 1) | Fixed | Fixed | Mostly fixed | Fixed |
| Cluster coupling (2) | Fixed | Fixed after ports | Needs edits in copied code | Fixed |
| Install per node (3) | Fixed | Partly, then fixed | Unchanged | Fixed |
| Seeing and recovering (4) | Fixed | Fixed | Fixed | Fixed |
| Cost of adding things (5) | Fixed | Fixed | Unchanged | Fixed |
| Strategy from snapshots | Lost | Kept | Kept | Kept, by the one port |
| Second integration tool | xia2 or fast_dp | RAPD 2's integrate, called then ported | RAPD 2's integrate | fast_dp, then xia2 |
| Code written to be thrown away | None | Adapters to RAPD 2 pipelines | None | None |
| Old results | Import | Import | Native | Import |
| Code owned afterwards | Least | Moderate | Most | A little more than A |

The first version gave a "rough effort" row of four to six, six to nine and three to five months for A, B and C. Those figures were for a scope without the new functions and are not comparable with section 8.3. The ratios between the options are unchanged in one respect: the new functions (groups, samples, decisions, provenance, the record, structure solution) cost about the same under any option that satisfies the requirements, so the options differ only in the tools and the transition.

---

## 8. Order of work, running beside RAPD 2, and effort

*Rewritten 2026-11-28. Everything in this section is recommendation or inference.*

### 8.1 Order

Each step has a test for "done". Durations are in section 8.3. Steps 4 and 5 can overlap with step 3 where a second person is available, because they depend on the contract and the hub, not on each other.

**Step 0. Measure before building (about two weeks, alongside step 1).** The two tightest targets depend on program run times that nobody has measured on the machines rapd3 will use (R 5.3.6). On one candidate machine of each kind, with NE-CAT's own NXmx data:

- mxi from images to scaled data, on a typical dataset and on a large or dense one;
- fast_dp on the same datasets;
- Labelit and BEST on an NXmx snapshot, including any conversion step they need.

And ask the beamline how a completed file is announced. *Done when:* there is a table of those times, and the maintainer has said whether the 30-second and 2-minute targets stand as written or are restated for a typical dataset (R 9.1, question 8).

**Step 1. The first usable milestone: a personal system that reduces one dataset.** The contract for a dataset, a job and a result, with the `reduce` summary, the outcome vocabulary and provenance. The shared runner. The `mxi` tool. The hub on SQLite. A worker on the same machine. The command line. A page that lists datasets and shows a `reduce` result. *Done when:* on a machine with nothing but Python, `pip install rapd3 rapd3-pipelines mxi`, one command to start, and one command naming an NXmx master file produce a result in the browser with its statistics, its verdict and its provenance. This proves ease-of-use targets 1, 2 and 4 and the tool interface, and it is useful to a single user on its own.

**Step 2. The pool, and a second tool for the same question.** A second and third machine. Kinds. A job that waits for another. Cancel. Leases, and the kill tests of section 6.4. The `fastdp` tool. The comparison table. *Done when:* pulling the plug on a worker mid-job produces a visibly lost job that is re-run elsewhere; a machine started for snapshots is never offered an integration; and two reductions of one run by two tools sit in one table.

**Step 3. Snapshots and decisions; shadow running begins.** The `index-strategy` port. The judgement module. Decisions with deadlines and reasons. The NE-CAT sender. Sign-in through an OpenID Connect provider (at NE-CAT the Authenticator's, ADR 0010; Auth0 when this was written) and the access policy moved from `src/agent/ops/authz.py`. *Done when:* for a week of beamtime every snapshot and run at NE-CAT has a rapd3 result and decision beside RAPD 2's, with a comparison report and the distribution of answer times on the pool. Section 8.2 describes the arrangement.

**Step 4. Samples, projects, groups and the after-run checks.** The sample and project copies and their adapters. Crystals. Dataset groups, the three ways they form, and the `combine-mxi` tool. The `assess` tool. *Done when:* a group's summary updates by itself when a member arrives, and each dataset on the session page shows its sample and project.

**Step 5. The rest of the record.** Search across sessions, bundles, image display, the staff and pool views, marking, request forms for re-integration and re-indexing, the `xia2` tool, and the agent package. *Done when:* every row marked for the first release in the inventory (R 6.1) can be demonstrated.

**Step 6. Structure solution.** The `solve` and `fit-ligand` tools, the planner rules that start them, and the 3D view. *Done when:* for a project with a reference model, "it solves" and a difference map appear without anyone asking, and they agree with RAPD 2's MR and DIMPLE results on the same data.

**Step 7. Cut-over.** The timing targets are measured on the actual pool and the decision exchange is agreed with the owner of the collection software. Then one beamline for a shift with staff watching, then for a run, then both. RAPD 2 becomes read-only.

**Step 8. Retiring RAPD 2.** RAPD 2's services are switched off; its database stays read-only with a small viewer for old results. *Revised 2026-12-02:* old results are no longer imported.

Later, and not holding up cut-over (R 3.6): serial data, fragment-screening projects, processing of uploaded outside data, share links for people outside a group, readers for other detectors, and a PostgreSQL back end if a site asks for one.

### 8.2 Running alongside RAPD 2 at NE-CAT

**Settled.** rapd3 is built alongside RAPD 2 as a separate project.

- **Same inputs, read separately.** A Redis stream can have several consumer groups, each with its own position and pending list (<https://redis.io/docs/latest/develop/data-types/streams/>). RAPD 2's monitors use named groups (`src/sites/necat.yaml:185`, `:196`). rapd3's sender can therefore read the same image and run streams under its own group name without disturbing RAPD 2, or read a parallel stream, as the commented-out `rapd_test` stream names in that file suggest has been done before (`:182`, `:193`). This should be confirmed on NE-CAT's Redis before relying on it.
- **Both systems must be able to read what the beamline writes.** rapd3 reads NXmx only. RAPD 2's NE-CAT detector module expects CBF image names (`src/sites/detectors/necat_dectris_eiger2_16m.py:60-62`). When the beamlines change to NXmx, and what RAPD 2 reads during the overlap, decides when shadow running can start. That is not stated in the requirements (section 9.1).
- **Images are read-only**, so both systems can process the same data.
- **Separate outputs.** rapd3 writes work directories under its own root and results into its own database. Nothing in RAPD 2's MongoDB or Redis queues is written.
- **Separate compute.** Start with two or three machines taken out of Slurm, or never in it, running rapd3 workers: at least one that takes snapshots and one that takes integrations. Move machines over as confidence grows. Because a worker is one process, moving a machine is draining it in Slurm and starting the worker.
- **Invisible to users at first.** Staff-only sign-in on the rapd3 page during shadow running.
- **Decisions are recorded, not acted on.** During shadow running rapd3 writes its decisions to its own record. Nothing is sent to the live collection software until the exchange has been agreed.
- **RAPD 2 is the reference, and rapd3 never runs it.** For every dataset both systems processed, a script reads RAPD 2's result from RAPD 2's own record, read-only, and compares cell, space group, resolution limit, completeness, CC½ and R-merge with rapd3's, listing disagreements. This replaces the first version's plan to call RAPD 2's pipelines from rapd3 workers. The same comparison between two rapd3 tools on one dataset, mxi against fast_dp, is the evidence for choosing the standard tool. This is what "trusted" can be measured by.
- **Users, groups, sessions, samples and projects.** Both systems must agree on who may see what. At NE-CAT a separate service, the Authenticator, keeps users, groups, projects and sessions, and RAPD calls it for them (`docs/adr/0006-sign-in-through-auth0-access-stays-in-rapd.md`). rapd3's hub does the same through its identity and sample adapters, so both systems read one source. A site without such a service, or a laptop, uses the adapters in which the hub keeps a minimal list of its own.
- **Requests.** Until cut-over, requests from users go to RAPD 2 only. Staff can issue the same requests to rapd3 to exercise it. At cut-over all requests move to rapd3, and RAPD 2 is not kept for structure solution (R 11, decision 4). One consequence (inference): the five groups that used SAD in 2026 (R 3.6) have none between cut-over and the later SAD work.
- **Going back.** Cut-over is a change of which page address users are given and which system's answers the beamline uses. RAPD 2 keeps running untouched until the legacy import, so returning to it is the same change in reverse.

### 8.3 Effort

**This is my inference.** It has no source beyond the comparisons stated below, and no rate of work has been measured for this team on work of this kind. Figures are person-weeks of focused work by a developer who knows RAPD 2. Treat the total as a range and the ratios between rows as more reliable than any one row.

| # | Work | Weeks | Basis |
|---:|---|---:|---|
| 1 | Contract: nine record types, six common summaries, outcomes, provenance | 3–4 | The first version allowed for three record types |
| 2 | Hub: store, queue with kinds, waiting and leases, events, HTTP interface, access policy, sign-in | 6–8 | The access and sign-in code moves from `src/agent/ops/` (716 lines) |
| 3 | Worker and shared runner, with the kill tests | 4–5 | |
| 4 | Command line, one-command start, NXmx header reader | 2–3 | |
| 5 | `mxi` tool | 2–3 | RAPD 2's mxi pipeline, 940 lines |
| 6 | `fastdp` and `xia2` tools | 2–4 | RAPD 2's wrappers, 704 and 829 lines |
| 7 | `index-strategy` port | 5–8 | 5,819 lines of RAPD 2 to move (pipeline and five plugins) |
| 8 | `assess` tool, with radiation damage and the cell lookup | 3–4 | Part of `analysis` (1,297 lines) plus one new measure |
| 9 | Dataset groups and the `combine-mxi` tool | 4–5 | New |
| 10 | Sample and project copies, three adapters, crystals | 3–4 | New |
| 11 | Judgement, decisions, deadlines, delivery, outcome | 3–4 | New |
| 12 | Web page: views per question, session, group, sample and project pages, live updates, request forms, search, comparison, staff and pool views, marking | 10–14 | New data layer; existing Angular skills and viewer components |
| 13 | Bundles and image display | 2–3 | New |
| 14 | NE-CAT site package: sender and decision publisher | 3–4 | Port of the stream consumer and run logic |
| 15 | Agent package | 2–3 | Reuse of `src/agent/` |
| 16 | Shadow running: comparison, timings on the pool, fixes | 6–8 | |
| | **Core, ready for the first release** | **60–84** | |
| 17 | `solve` tool | 3–5 | `mr` pipeline and Phaser plugin, 1,506 lines |
| 18 | `fit-ligand` tool and the 3D view | 3–4 | `dimple` pipeline, 722 lines |
| 19 | Planner rules for automatic start; request forms | 2–3 | New |
| 20 | Comparison with RAPD 2's MR and DIMPLE results | 2–4 | |
| | **Structure solution** | **10–16** | |
| 21 | Cut-over at NE-CAT | 2–3 | |
| 22 | Legacy import and plain viewer | 2–3 | The first version's "a few weeks". *Dropped 2026-12-02;* a read-only viewer on RAPD 2's database remains, much smaller |
| | **Cut-over and old results** | **4–6** | |
| | **Total to cut-over with old results imported** | **74–106** | |

The first usable milestone, step 1 of section 8.1, draws on parts of rows 1 to 5 and 12 and is about ten weeks of that.

In months: about 14 to 19 person-months for the core, 2.5 to 4 for structure solution, 1 to 1.5 for cut-over and the import. **About 17 to 25 person-months in all.**

**How this relates to the first version's six to nine months.** That figure was for a platform plus RAPD 2's pipelines called and then ported. The first version put the contract, hub, worker and a first page at roughly three months. Rows 1 to 4 are the same parts without the page and come to 15 to 20 weeks, because the contract and the queue now carry more. The larger difference is the scope the requirements added, which the first version did not cover: dataset groups (row 9), samples and projects (10), decisions (11), the wider record (most of 12, and 13), the after-run checks beyond what RAPD 2 has (part of 8), and structure solution as a condition of cut-over (17 to 20). Against that, one large item has gone: the port of `integrate`.

**Calendar time.** One person working on nothing else would take the 17 to 25 months. A second person shortens it, but not by half: the contract and the hub come first and everything else waits on them. If a second person does the web page, bundles, image display, the agent package and the legacy import (rows 12, 13, 15 and 22: 16 to 23 weeks), the rest is 58 to 83 weeks, which is about 13 to 19 months of calendar time. The FastEP pipeline is a reminder of the other direction: it took from March to October 2026 beside other duties (section 3.5), so part-time work stretches these figures several times over.

**Where the estimate is most likely to be wrong.**

- *The web page* (row 12) is the largest row and the least defined.
- *The `index-strategy` port* (row 7) is old code with many special cases, and its target has no margin.
- *Shadow running* (row 16) is where what was not foreseen shows up.
- *Work that belongs to others* is not counted at all: the Authenticator's two new fields and whatever interface it offers, the collection software's side of the decision exchange, and the beamlines' change to NXmx.

**Not included.** SAD (not planned: R 11.1 decision 13), serial data, fragment campaigns, outside-data upload, share links, other detectors and sites, a PostgreSQL back end, and one contingency: a direct XDS tool carrying RAPD 2's recovery behaviour, perhaps four to six weeks, needed only if shadow comparison shows fast_dp falls short (section 5.2).

**What would shorten the path to cut-over.** These are levers, not recommendations; each changes something the maintainer has decided or accepted.

- Defer the `xia2` tool until after cut-over (about 1 to 2 weeks).
- Let search across sessions, bundles and image display follow cut-over (about 5 to 7 weeks). They are new in rapd3, so no user would lose anything at cut-over, but they are marked first release.
- Keep RAPD 2's page for old results for longer, and do the legacy import later (2 to 3 weeks moved, not saved). *Moot from 2026-12-02:* there is no import.

---

## 9. Open questions, requirements at risk, and what could not be verified

### 9.1 Questions for the maintainer

*Revised 2026-11-28.* The first version asked ten questions. Three have been answered and are removed: whether "one laptop, nothing else to install" is worth supporting SQLite (yes: SQLite is the default, R 5.1); whether mxi belongs to the shared package or a site add-on (neither: it is the first integration tool, R 8.2); and whether XDS on one machine is acceptable during collection (nothing is processed during collection, and the pool is mixed: R 11, decisions 2 and 5). The questions about requirements are kept in the requirements document (R 9.1) and are not repeated here. What follows is what the design needs answered.

**Kept from the first version, narrowed.**

1. **Strategy.** The design ports RAPD's index-plus-strategy pipeline as it is, because nothing maintained replaces it. Should it be compared against EDNA2 before the port is started (section 4.2)? This is the largest single port.
2. **Repositories.** *Answered 2026-11-28:* one public repository, `APS-24ID/rapd3`, holding the packages, with `rapd3-necat` in a private repository of its own. *Amended 2026-12-04:* `rapd3-necat` moves into the public repository under `sites/necat/`, and NE-CAT's configuration goes in a private `rapd3-necat-config` (ADR 0012).
3. **Workers without a shared filesystem.** At NE-CAT the pool shares storage with the beamlines (R 11, decision 5). Should a machine that cannot see the storage be able to join elsewhere, with data and results moved through the hub? It widens "link any computer" and adds a file-transfer problem.
4. **Users, groups and sessions away from NE-CAT.** For other sites and for a personal system, is a minimal built-in list of users and groups acceptable, and are sessions optional there?
5. **Old results.** How large is the MongoDB data, how much is in GridFS, and do the file paths that results reference still exist? How far back must old results stay fully rendered, as opposed to listed with their summary and files? The answer sets the size of the SQLite file after the import. *Revised 2026-12-02:* there is no import; what remains is how long RAPD 2's database is kept.
6. **The web framework.** Keep Angular with one renderer per question, as recommended, or take the opportunity to move to something smaller?
7. **Other beamlines.** Is there a second site willing to try rapd3 early? One real outside deployment is the best test of "simple to deploy anywhere".

**New, arising from this design.**

8. **How is a completed file announced?** The NE-CAT sender needs something to tell it that a snapshot's or a run's NXmx file is complete (section 5.5; R 9.1, question 3).
9. **When do the beamlines change to NXmx, and what does RAPD 2 read in the overlap?** Shadow running needs both systems to read the same data (section 8.2).
10. **How does rapd3 read the Authenticator?** Through an interface it offers, which I recommend, or from its database (section 5.9; R 9.1, question 6). *Answered 2026-12-03 (ADR 0009).*
11. **Which XDS-based second tool?** The design chooses fast_dp, with xia2 as a third tool, and keeps a direct XDS tool as a contingency (section 5.2). The maintainer may prefer a different order.
12. **Is PostgreSQL wanted at all for NE-CAT?** The design uses SQLite there and does not build a second back end until a site asks (section 5.3). *Overtaken 2026-12-20 (ADR 0015).*
13. **May a group's summary use only the standard tool's results at first?** Combining members reduced by different programs is left for later (section 5.9).
14. **May the hub's host see the image storage?** Image display is designed that way (section 5.6).
15. **Is a gap in SAD after cut-over acceptable?** *Answered 2026-11-29:* SAD is not planned and may never be a requirement (R 11.1 decision 13). Five groups used it in 2026; what they do after cut-over is a question for NE-CAT, not for the design.
16. **Which MongoDB holds the shared record?** *Answered 2026-11-29:* a new database, with RAPD 2's results copied in (section 5.3; ADR 0001).

### 9.2 Requirements the design cannot yet satisfy, or that are at risk

Each line is inference unless marked.

| Requirement | Why it is not yet satisfied or is at risk | What would settle it |
|---|---|---|
| Snapshot answer under 30 s (R 3.1) | Today 61% of solved snapshots arrive within 30 s (R 6.3). The design removes queueing behind integrations and the hops of the launch path, but the run time of Labelit and BEST is what it is, and a conversion from NXmx may be added to it | Step 0 of section 8.1 |
| Final data within 2 min of the last frame (R 3.1) | Processing starts only when the file is complete, on one machine. mxi's stated times are its authors', on their hardware (R 5.3.6). If mxi is not ready and `fastdp` is the standard tool, the target is unlikely to be met on one machine | Step 0; shadow running |
| Group summary within 2 min (R 3.1) | Scaling cost grows with the number of members, and no timings for many crystals are published for mxi (R 5.3.6) | A target stated for a group size; measurement |
| A response time the collection software can rely on (R 3.2) | The design guarantees an answer at the deadline, which may be "no answer in time". It cannot guarantee that the real answer arrives by then: each kind of machine is finite | Pool sizing and measurement (R 9.1, question 1) |
| The decision exchange (R 3.2) | rapd3's half is designed. The field list, the channel, the deadlines and the outcome report need the owner of the collection software | R 9.1, question 2 |
| A negative answer that says why (R 3.1; a recommendation the maintainer has not confirmed) | The rules that choose a reason are new and untested | Tuning against RAPD 2's recorded snapshots |
| Groups by "same sample" (R 3.3) | A sample is a puck position; several crystals on one loop share it (verified in the schema, R 3.5) | R 9.1, question 5 |
| A group name and a ligand per sample (R 3.5) | Both depend on additions to the Authenticator's schema that nobody has been named to approve | R 9.1, question 4 |
| Automatic test of a predicted model (R 3.6) | Verified absent: the project has no field for the identifier RAPD 2 uses to fetch one (R 3.5) | R 9.1, question 15 |
| "It solves" (R 3.6) | No rule and no target time have been set | R 9.1, question 14 |
| Radiation-damage analysis (R 3.1) | Not designed. No measure has been chosen. A first version could be a rule on the per-image scale figures that the scaling step already produces (mxi's report plots the scale by image: its `docs/commands.md`, read 2026-11-28) | R 9.1, question 18 |
| Unit-cell lookup as first-release feedback (R 3.1) | RAPD 2's lookup calls an outside web service (`src/plugins/pdbquery.py:64`, `:381-427`), so the compute machines would need that access, or rapd3 a local table | R 9.1, question 17 |
| mxi as the standard tool (R 1) | Eight weeks old; 19 production results at NE-CAT (R 5.3.7). The design contains the risk by making the standard tool a setting, not by removing it | Shadow comparison against RAPD 2 and `fastdp` |

### 9.3 Things I could not verify

**Added in the revision of 2026-11-28.**

- Timings of any program on a single machine of the kind rapd3 will use.
- Whether Labelit, Mosflm and BEST can read NE-CAT's NXmx snapshots without conversion, and which plug-in library XDS, and so fast_dp, would use to read NE-CAT's NXmx runs.
- Whether fast_dp handles the XDS failures that RAPD 2's `integrate` recovers from.
- The encoding of the `summary` group in mxi's output file. I read that it exists and that `mxi show --summary` prints it.
- How the Authenticator offers its records to other programs. Only its two schema files were read, for the requirements document.
- hdf5plugin's current release and wheels: taken from the requirements document (R 5.3.2), not re-checked. The same goes for every other outside fact cited as "R".
- Which MCP library the agent package would use, and its availability on PyPI: not checked; RAPD 2's server already depends on one.
- How large the hub's SQLite file would be at NE-CAT (old results are not imported, decided 2026-12-02).
- What rule RAPD 2 applies to Phaser's scores to call a structure solved.
- That SQLite is adequate at NE-CAT's load is an inference from SQLite's published guidance and RAPD 2's counts, not a measurement.

The rest of this list is from the first version of 2026-11-27.

**About RAPD 2 in production.**

- How many processes, launchers and compute nodes actually run at NE-CAT today. Section 3.1 is read from code, scripts and one runbook.
- Whether the configured shell launcher is in use, and so whether the missing `launch_dir` key (section 3.1) fails in practice.
- Whether the in-process command-line path contacts Redis when the site defines Redis settings. The earlier review inferred that it does; I did not run it. This no longer matters: the design does not call RAPD 2's pipelines.
- The site-edited `forkxds` and the beamline's stream producers, which are outside the repository.
- Which files in `src/launch/` are dead. The earlier review lists `rapd_cluster.py`, `rapd_launcher_socket.py`, `perform_action.py` and the qsub adapter; I did not re-check.
- Whether the earlier review's other findings still hold. I used "Claude outputs/rapd2-review.md" and its details file as leads and cite only what I re-read in the code.

**About outside tools.**

- XDS: the Max Planck site could not be read (certificate error). The current build date comes from a search snippet; licensing comes from DECTRIS and the XDS wiki. No explicit clause about containers was found.
- CCP4: no official conda channel or container image was found, which is an absence, not a stated policy. A current page listing Refmac, xia2 and iMosflm as bundled was not found.
- autoPROC: the redistribution wording was read from the manual's licence page; consortium terms are not public.
- BEST, Mosflm and Dozor licence texts were not found at their owners' sites.
- SBGrid: fees, and an explicit rule about non-member machines.
- PGQueuer: whether a blocking handler keeps its heartbeat alive, and how the 30-second default relates to the advice to exceed the longest job. Its routing and worker-identity behaviour was read from source, not documentation.
- Chancy: how cancellation reaches a running job.
- Procrastinate, PGQueuer, Chancy, Dramatiq, Huey: no explicit statement of macOS support.
- RQ: how long before an abandoned job is collected.
- HTCondor: an explicit statement that a job returns to idle after a failed reconnect; multi-machine set-up on macOS; any web dashboard.
- Nomad: how priority orders pending batch jobs, given two differing pages; whether pending work survives a server restart.
- Prefect: what happens to a worker's subprocesses when the worker dies.
- Redis streams: that a second consumer group receives every entry is implied by the per-group position the documentation describes; the section that states it outright was beyond what the fetch returned.
- dxtbx: whether its models can generate XDS input good enough to replace RAPD's per-site templates. Not researched from a primary source. This no longer matters: the design does not use dxtbx.
- Zocalo: whether Diamond's production has fully moved from ActiveMQ to RabbitMQ.
- ESRF: whether ISPyB has now been retired there; the last primary statement found is from November 2024.
- APS: current processing software at the other MX sectors, the Data Management system's licence, and whether the sector 24 deployment is in production use.
- MAX IV, ALS and the Australian Synchrotron: pages unreachable or without a pipeline list.
- Version dates for FerretDB 2.7.0, Redis 8.12.0 and Graphile Worker 0.18.0 showed day and month only.

**Effort estimates** in sections 1 and 8.3 are my inference and have no source.

---

## 10. Sources

### 10.1 Key code references

| Topic | Reference |
|---|---|
| Launcher entries, lock files, cluster adapter setting | `src/sites/necat.yaml:239`, `:330`, `:336`, `:341-396` |
| Stream and consumer-group settings | `src/sites/necat.yaml:178-196` |
| Site loading and environment substitution | `src/utils/site.py:39-50`, `:62-73`, `:198-211` |
| Controller start-up, job push, result handling, request routing | `src/control/controller.py:140-182`, `:408-417`, `:1520-1541`, `:1596-1630` |
| Controller result server | `src/control/control_server.py:96` |
| Launcher manager | `src/launch/rapd_launcher_manager.py:104-108`, `:122`, `:159-160`, `:192-209`, `:254-285` |
| Launcher | `src/launch/rapd_launcher.py:147-152`, `:210`, `:222-267`, `:377-379` |
| Slurm and shell adapters | `src/launch/launcher_adapters/slurm.py:107`, `:144`, `:155-206`; `shell_simple.py:78-99` |
| `rapd.launch` | `src/launch/rapd_launch.py:99-104`, `:131-137`, `:166-179`, `:228` |
| NE-CAT cluster adapter | `src/sites/cluster/necat.py:65-147`, `:265-350`, `:471-489`, `:505-549`, `:575-576` |
| Heartbeat keys | `src/utils/overwatch.py:56`, `:176-181` |
| Lock helper | `src/utils/lock.py:34-63` |
| Pipeline messaging | `src/utils/communicate.py:51-62`, `:85-103` |
| Cluster branches in pipelines | `src/pipelines/mr/pipeline.py:163-176`; `analysis/pipeline.py:171-185`; `sad/pipeline.py:180-182`; `dimple/pipeline.py:151`; `index/pipeline.py:316-351`; `integrate/pipeline.py:254-297`; `sad/handler.py:145-154`; `fastep/handler.py:158-164`; `src/plugins/labelit.py:149-182` |
| Integrate at NE-CAT: the job starts on the first frame and waits for the last (corrected 2026-11-28) | `src/pipelines/integrate/pipeline.py:469-517`, `:743-769` |
| Integrate: the resolution rule and the recovery from XDS failures | `src/pipelines/integrate/pipeline.py:1736-1904`, `:2159-2185` |
| Sizes of the pipelines and plugins the tools start from (`wc -l`, 2026-11-28) | `src/pipelines/mxi/pipeline.py` 940; `fastdp/pipeline.py` 704; `xia2/pipeline.py` 829; `index/pipeline.py` 2,068; `analysis/pipeline.py` 1,297; `mr/pipeline.py` 947; `dimple/pipeline.py` 722; `src/plugins/labelit.py` 1,931; `best.py` 954; `raddose.py` 360; `mosflm.py` 132; `dozor.py` 374; `phaser.py` 559 |
| Structure search: unit-cell lookup, contaminant list, model download and preparation, AlphaFold fetch; the Phaser test | `src/plugins/pdbquery.py:64`, `:292-380`, `:381-477`, `:525-616`, `:664-699`, `:701`; `src/pipelines/analysis/pipeline.py:488-565`; `src/plugins/phaser.py:83`, `:448-450`, `:549-551` |
| What is published to the remote-access system; the dormant strategy fields; the archive with checksums | `src/sites/site_adapters/necat_remote.py:233-274`, `:430-522`, `:564-698`; `src/sites/site_adapters/necat.py:125-249` |
| HDF5 master converted to CBF before the strategy programs read it | `src/utils/convert_hdf5_cbf.py:191` |
| NE-CAT detector module expects CBF image names | `src/sites/detectors/necat_dectris_eiger2_16m.py:60-62` |
| The requirements this design answers to, and their production counts | `docs/research/rapd3-what-it-does.md` (cited as "R") |
| Result storage | `src/database/mongodb_adapter.py:466`, `:868-902` |
| Detector registry and a site detector module | `src/detectors/detector_list.py:29-78`; `src/sites/detectors/necat_dectris_eiger2_16m.py:71-170`, `:217-336` |
| Image monitor | `src/sites/monitors/image_monitors/24-ID-E.py:201-343` |
| Pipeline generator | `src/generators/pipeline.py:96-278` |
| Agent RUN operations and builders | `src/agent/ops/run.py:1-22`, `:209`, `:297`; `src/agent/ops/command_builders.py:232`, `:270`; `src/agent/ops/authz.py` |
| Backend result schema and registration | `ui/backends/backend/src/results/schemas/fastep_result.schema.ts:7-19`; `results.module.ts:41`, `:102`; `results.service.ts:103-105`, `:146`, `:283` |
| Backend live channel | `ui/backends/backend/src/gateways/client-websocket/client-websocket.gateway.ts:449-454`, `:1481` |
| Frontend registries | `ui/frontends/apps/frontend/src/app/app.routes.ts:34`, `:121`, `:204`, `:300`; `apps/dev-frontend/src/app/app.component.ts:69-84`; `libs/mx/src/index.ts:49` |
| Pipeline-to-component naming rule | `docs/ui.md:60-77` |
| Install and local environment | `install/README.md:12-43`, `:241-243`; `install/create_scripts.sh:31-56`; `src/agent/local_run_env.sh:5-10`, `:63-88`, `:137-143` |
| Start and stop scripts, deployment layout | `scripts/restart_rapd_control.sh:13`, `:35`, `:43`; `scripts/restart_rapd_launcher_slurm.sh:4-8`, `:34`, `:42`; `docs/runbooks/auth0-cutover.md:17-23` |
| FastEP history | merges `eed087b0`, `a48e83ef`, `3eddc642`; first commit `cc11a56b` |
| Decision records | `docs/adr/0002-…`, `0003-…`, `0006-…` |
| CI runners | `docs/ci_runners.md:12-41` |

### 10.2 External sources

**Read for the revision of 2026-11-28**
- PyPI JSON interface, `https://pypi.org/pypi/<name>/json`, for fastapi, pydantic, pydantic-core, sqlalchemy, uvicorn, starlette, httpx, h5py and mxi
- <https://www.sqlite.org/whentouse.html> (also listed below; re-read directly)
- <https://www.mongodb.com/docs/manual/reference/method/ObjectId/>
- <https://wiki.uni-konstanz.de/pub/xds/XDS_html_doc/html_doc/xds_parameters.html> (also listed below; re-read directly for `LIB=`)
- <https://github.com/APS-24ID/mxi>: `docs/output.md` and `docs/commands.md` on the main branch
- Every other outside fact in the revised sections is taken from `docs/research/rapd3-what-it-does.md` and cited as "R" with that document's section or source key

**Read for the first version, 2026-11-27**

**PostgreSQL, SQLite, MongoDB, Redis**
- <https://www.postgresql.org/docs/current/sql-select.html>
- <https://www.postgresql.org/docs/current/sql-notify.html>
- <https://www.postgresql.org/docs/current/sql-listen.html>
- <https://www.postgresql.org/docs/current/datatype-json.html>
- <https://www.postgresql.org/support/versioning/>
- <https://www.postgresql.org/about/licence/>
- <https://www.sqlite.org/wal.html>
- <https://www.sqlite.org/useovernet.html>
- <https://www.sqlite.org/whentouse.html>
- <https://www.sqlite.org/json1.html>
- <https://www.mongodb.com/docs/manual/changeStreams/>
- <https://www.mongodb.com/legal/support-policy/lifecycles>
- <https://www.mongodb.com/legal/licensing/server-side-public-license/faq>
- <https://www.mongodb.com/docs/database-tools/mongoexport/>
- <https://github.com/FerretDB/FerretDB>
- <https://raw.githubusercontent.com/FerretDB/FerretDB/main/website/docs/migration/compatibility.md>
- <https://pgloader.readthedocs.io/en/latest/>
- <https://github.com/EnterpriseDB/mongo_fdw>
- <https://redis.io/docs/latest/develop/pubsub/>
- <https://redis.io/docs/latest/develop/data-types/streams/>
- <https://redis.io/legal/licenses/>
- <https://valkey.io/topics/migration/>
- <https://pypi.org/project/SQLAlchemy/>
- <https://docs.sqlalchemy.org/en/21/core/type_basics.html>

**Queues and schedulers**
- <https://pypi.org/project/procrastinate/>
- <https://github.com/procrastinate-org/procrastinate>
- <https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html>
- <https://procrastinate.readthedocs.io/en/stable/howto/advanced/cancellation.html>
- <https://raw.githubusercontent.com/procrastinate-org/procrastinate/main/procrastinate/sql/schema.sql>
- <https://pypi.org/project/pgqueuer/>
- <https://github.com/janbjorge/pgqueuer/releases>
- <https://janbjorge.github.io/pgqueuer/guides/heartbeat/>
- <https://janbjorge.github.io/pgqueuer/guides/reliability/>
- <https://janbjorge.github.io/pgqueuer/guides/deployment/>
- <https://janbjorge.github.io/pgqueuer/getting-started/core-concepts/>
- <https://janbjorge.github.io/pgqueuer/integrations/web-dashboard/>
- <https://pypi.org/project/chancy/>
- <https://tkte.ch/chancy/chancy.worker.html>
- <https://tkte.ch/chancy/chancy.plugins.recovery.html>
- <https://pgboss.io/api/jobs>
- <https://worker.graphile.org/docs/error-handling>
- <https://pypi.org/project/rq/>
- <https://python-rq.org/docs/>
- <https://python-rq.org/docs/workers/>
- <https://python-rq.org/docs/results/>
- <https://python-rq.org/docs/monitoring/>
- <https://docs.celeryq.dev/en/stable/userguide/tasks.html>
- <https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html>
- <https://dramatiq.io/advanced.html>
- <https://dramatiq.io/reference.html>
- <https://github.com/python-arq/arq>
- <https://huey.readthedocs.io/en/latest/guide.html>
- <https://huey.readthedocs.io/en/latest/api.html>
- <https://docs.nats.io/learn/jetstream/worker-pool>
- <https://docs.nats.io/learn/jetstream/acknowledgment>
- <https://distributed.dask.org/en/stable/resilience.html>
- <https://docs.ray.io/en/latest/ray-core/fault_tolerance/gcs.html>
- <https://docs.ray.io/en/latest/cluster/getting-started.html>
- <https://www.prefect.io/docs/v3/concepts/server>
- <https://www.prefect.io/docs/v3/concepts/workers>
- <https://www.prefect.io/docs/v3/advanced/detect-zombie-flows>
- <https://docs.temporal.io/temporal-service/temporal-server>
- <https://docs.temporal.io/temporal-service/persistence>
- <https://docs.temporal.io/encyclopedia/detecting-activity-failures>
- <https://htcondor.readthedocs.io/en/latest/getting-htcondor/admin-quick-start.html>
- <https://htcondor.readthedocs.io/en/latest/getting-htcondor/install-linux-as-root.html>
- <https://htcondor.readthedocs.io/en/latest/getting-htcondor/install-macos-as-root.html>
- <https://htcondor.readthedocs.io/en/latest/users-manual/special-environment-considerations.html>
- <https://htcondor.readthedocs.io/en/latest/admin-manual/configuration/schedd.html>
- <https://htcondor.readthedocs.io/en/latest/version-history/lts-versions-26-0.html>
- <https://developer.hashicorp.com/nomad/docs/what-is-nomad>
- <https://developer.hashicorp.com/nomad/docs/configuration/server>
- <https://developer.hashicorp.com/nomad/docs/job-specification/job>
- <https://developer.hashicorp.com/nomad/docs/concepts/scheduling/how-scheduling-works>
- <https://github.com/hashicorp/nomad/blob/main/LICENSE>
- <https://it4innovations.github.io/hyperqueue/stable/installation/>
- <https://it4innovations.github.io/hyperqueue/stable/jobs/failure/>
- <https://it4innovations.github.io/hyperqueue/stable/jobs/jobs/>
- <https://it4innovations.github.io/hyperqueue/stable/deployment/server/>
- <https://slurm.schedmd.com/quickstart_admin.html>
- <https://docs.gitlab.com/runner/>

**Crystallography software, licences and packaging**
- <https://dectris.com/en/detectors/XDS/>
- <https://download.dectris.cloud/xds/help/terms-of-use.html>
- <https://wiki.uni-konstanz.de/xds/index.php/Installation>
- <https://wiki.uni-konstanz.de/xds/index.php/Performance>
- <https://wiki.uni-konstanz.de/pub/xds/XDS_html_doc/html_doc/xds_parameters.html>
- <https://www.ccp4.ac.uk/licensing/CCP4_Academic_Software_Licence_UKRI_July_2021.pdf>
- <https://www.ccp4.ac.uk/licensing/third_party_licences.html>
- <https://www.ccp4.ac.uk/download/>
- <https://phenix-online.org/phenixwebsite_static/mainsite/files/license/LICENSE>
- <https://www.globalphasing.com/autoproc/manual/autoPROC1.html>
- <https://www.globalphasing.com/autoproc/manual/appendix1.html>
- <https://www.globalphasing.com/autoproc/manual/installation/common/production_academic_licence.html>
- <https://www.globalphasing.com/autoproc/ReleaseNotes/ReleaseNotes-autoPROC_snapshot_20260424.txt>
- <https://sbgrid.org/software/access-software>
- <https://sbgrid.org/software/titles/best>
- <https://docs.sbgrid.org/usage/apptainer/>
- <https://docs.sbgrid.org/installation/installing_sbgrid/>
- <https://dials.github.io/license.html>
- <https://api.github.com/repos/dials/dials/releases/latest>
- <https://anaconda.org/conda-forge/dials>
- <https://anaconda.org/conda-forge/xia2>
- <https://anaconda.org/conda-forge/cctbx-base>
- <https://api.github.com/repos/cctbx/dxtbx/contents/src/dxtbx/format>
- <https://xia2.github.io/using_xia2.html>
- <https://xia2.github.io/program_output.html>
- <https://raw.githubusercontent.com/xia2/xia2/main/src/xia2/cli/xia2_main.py>
- <https://pypi.org/pypi/fast_dp/json>
- <https://ccp4.github.io/dimple/>
- <https://github.com/GarmanGroup/RADDOSE-3D>
- <https://pixi.prefix.dev/latest/workspace/multi_platform_configuration/>
- <https://github.com/conda/conda-lock>
- <https://apptainer.org/docs/user/latest/security.html>
- <https://apptainer.org/docs/user/latest/bind_paths_and_mounts.html>
- <https://apptainer.org/docs/admin/latest/installation.html>
- <https://docs.docker.com/engine/security/rootless/>

**Facilities**
- <https://raw.githubusercontent.com/DiamondLightSource/python-zocalo/main/README.rst>
- <https://zocalo.readthedocs.io/en/latest/getting_started.html>
- <https://raw.githubusercontent.com/DiamondLightSource/python-zocalo/main/src/zocalo/util/slurm/__init__.py>
- <https://api.github.com/repos/DiamondLightSource/python-dlstbx/contents/src/dlstbx/services>
- <https://raw.githubusercontent.com/DiamondLightSource/ispyb-database/main/schemas/ispyb/tables.sql>
- <https://github.com/DiamondLightSource/SynchWeb>
- <https://raw.githubusercontent.com/rhfogh/mxlims_data_model/main/README.md>
- <https://www.esrf.fr/UsersAndScience/Experiments/macromolecular-crystallography-x-ray-imaging-scattering-mxis/How_to_use_our_beamlines/Run_Your_Experiment/automatic-data-processing>
- <https://github.com/olofsvensson/edna2>
- <https://api.github.com/repos/olofsvensson/edna2/contents/src/edna2/tasks>
- <https://ewoks.readthedocs.io/en/latest/>
- <https://pypi.org/pypi/ewoksjob/json>
- <https://indico.elettra.eu/event/47/contributions/1001/attachments/237/622/ISPyB_MXCube%20Nov%202024%20ELETTRA%20ESRF.pdf>
- <https://www.mxcube.org/mxcube/>
- <https://mxcubecore.readthedocs.io/en/latest/dev/lims-integration.html>
- <https://raw.githubusercontent.com/bluesky/tiled/main/docs/source/explanations/architecture.md>
- <https://pypi.org/pypi/tiled/json>
- <https://nsls-ii.github.io/lsdc/architecture/overview.html>
- <https://raw.githubusercontent.com/NSLS2/fragflows/main/README.md>
- <https://git.aps.anl.gov/DM/dm-docs/-/wikis/DM/Beamline-Services/Workflow-Processing-Service>
- <https://git.aps.anl.gov/DM/dm-docs/-/wikis/DM/Deployments>
- <https://www.gmca.aps.anl.gov/computing/jbluice-autoprocessing.html>
- <https://smb.slac.stanford.edu/facilities/software/blu-ice/processing_tab.html>
- <https://www.psi.ch/en/sls/pxi/data-processing>
- <https://www.embl.org/groups/macromolecular-crystallography/beamline-p14/>

**Web**
- <https://fastapi.tiangolo.com/features/>
- <https://fastapi.tiangolo.com/tutorial/server-sent-events/>
- <https://pydantic.dev/docs/validation/latest/concepts/json_schema/>
- <https://openapi-ts.dev/introduction>
- <https://html.spec.whatwg.org/multipage/server-sent-events.html>
- <https://developer.mozilla.org/en-US/docs/Web/API/EventSource>
- <https://www.rfc-editor.org/rfc/rfc6455>
- <https://angular.dev/reference/releases>
- <https://svelte.dev/docs/kit/adapter-static>
- <https://htmx.org/extensions/sse/>
- <https://docs.streamlit.io/develop/concepts/connections/authentication>
- <https://nicegui.io/documentation/section_configuration_deployment>
- <https://plotly.com/javascript/plotlyjs-function-reference/>
- <https://vega.github.io/vega-lite/>
- <https://auth0.com/docs/get-started/applications/configure-applications-with-oidc-discovery>
