# rapd3 phase 1: components and how they connect

*Written 2026-11-30 from `rapd3-phase1-plan.md` (cited as P), `rapd3-rebuild.md` (cited as D) and ADR 0003 (revised the same day for Redis messaging, which replaced ADR 0002), with RAPD 2's current behaviour read from its repository. It adds no decisions. Where it finds a gap in the plan, section 4 says so.*

*Since this was drawn:* the hub's store is MongoDB, not SQLite, and the outlet replaces the shared record and `rapd3-mongo` (ADRs 0015, 0016). remote reads the outlet's dataset summaries, not `events` (ADR 0019). The adapter is now a connector that talks to the hub over HTTP (ADR 0021). Redis may be a master with replicas behind Sentinel, for the hub, workers, sender and outlet alike.

Code paths cited as `src/...` refer to the RAPD 2 repository.

---

## 1. Components

![Phase 1 components at NE-CAT, with each connection coloured by type](figures/rapd3-phase1-components.png)

The same picture as a diagram that renders on GitHub follows. The figure is drawn by `figures/make_components_figure.py`; edit that and regenerate the PNG when the diagram changes.

```mermaid
flowchart TB
  classDef core fill:#EEEDFE,stroke:#534AB7,color:#3C3489
  classDef site fill:#E1F5EE,stroke:#0F6E56,color:#085041
  classDef outside fill:#F1EFE8,stroke:#5F5E5A,color:#444441

  redisIn["NE-CAT Redis<br/>image and run streams"]:::outside
  authn["Authenticator<br/>remote's records"]:::outside

  sender["NE-CAT sender<br/>signals data ready"]:::site
  adapter["NE-CAT adapter<br/>feeds records"]:::site
  cli["rapd3 process / watch<br/>command line"]:::core
  bus[("rapd3 Redis<br/>signals, records, jobs,<br/>worker events, events")]:::core

  subgraph hub["Hub: HTTP API, private SQLite store"]
    records["Records<br/>people, samples"]
    queue["Job queue<br/>pipelines, ranks"]
    planner["Planner<br/>mxi → DIMPLE"]
    events["Event log<br/>replayable"]
  end
  class hub core

  subgraph pool["Worker pool: one job per worker"]
    reduce["Worker · reduce<br/>mxi-reduce → mxi"]:::core
    ligand["Worker · fit-ligand<br/>dimple-refine → dimple"]:::core
  end

  storage["Image files<br/>one named storage location"]:::outside
  web["Web page, agents"]:::core
  shared["Shared record<br/>rapd3-mongo → MongoDB"]:::core
  copier["NE-CAT copier<br/>results to users' directories"]:::site
  userdirs["Users' process directories"]:::outside
  stats["necat-stats<br/>QA and usage"]:::outside
  remote["remote<br/>shows results (M6)"]:::outside

  redisIn -- "XREADGROUP,<br/>own consumer group" --> sender
  authn -- "change streams,<br/>read-only role" --> adapter
  sender -- "XADD signals" --> bus
  adapter -- "XADD records" --> bus
  bus -- "XREADGROUP signals, records,<br/>worker-events:*" --> hub
  hub -- "XADD jobs, events;<br/>reads heartbeat keys" --> bus
  bus <-- "XREADGROUP own jobs stream;<br/>XADD own worker-events;<br/>heartbeat key" --> pool
  pool -- "HTTP: result files" --> hub
  cli -- "HTTP; SSE for watch" --> hub
  authn -- "OIDC sign-in" --> hub
  storage -- "read in place" --> pool
  hub -- "SSE" --> web
  hub -- "MongoDB write" --> shared
  bus -- "XREADGROUP events,<br/>read-only user" --> remote
  shared -- "MongoDB read" --> stats
  bus -- "XREADGROUP events" --> copier
  hub -- "HTTP: result files" --> copier
  copier -- "file copy + SHA256SUMS" --> userdirs
  shared -- "MongoDB read" --> remote

  linkStyle 0,2,3,4,5,6,13,15 stroke:#D85A30,stroke-width:2px
  linkStyle 7,8,11,16 stroke:#378ADD,stroke-width:2px
  linkStyle 9 stroke:#BA7517,stroke-width:2px,stroke-dasharray:6 4
  linkStyle 1,12,14,18 stroke:#639922,stroke-width:2px
  linkStyle 10,17 stroke:#888780,stroke-width:2px,stroke-dasharray:3 3
```

This is NE-CAT's pool. On a single machine the rapd3 Redis node is replaced by the core's local back end, a SQLite file with the same streams, and there is no site package (ADR 0003). Lines are coloured by connection type: coral for a Redis stream, blue for HTTP (including Server-Sent Events), dashed amber for OIDC sign-in, green for MongoDB, and dashed grey for file access. Purple is the public core (`APS-24ID/rapd3`), including its Redis server, green is the NE-CAT site package (`rapd3-necat`, public under `sites/necat/` since 2026-12-05), grey is outside rapd3.

## 2. Connections

| From → to | Method | Source |
|---|---|---|
| Beamline Redis → sender | Redis streams read under the sender's own consumer group, so RAPD 2's monitors keep their messages | D 5.5, D 8.2; `src/sites/necat.yaml` stream settings |
| Sender → rapd3 Redis → hub | An entry on the `signals` stream: "this dataset is complete". The hub reads it through its consumer group | P 3.3; ADR 0003 |
| Command line → hub | `rapd3 process` and `rapd3 watch` are a person's commands, so they go over HTTP with sign-in; the hub turns `process` into the same signal | P 3.3; ADR 0003 |
| Authenticator → adapter | The `remote` database, read directly by a read-only role limited to six collections, with change streams and a nightly full comparison; nothing written back. *Decided 2026-12-03* (P 8.1, decision 19; ADR 0009); before, the HTTP interface on a timer was the leading option | P 3.1 |
| Adapter → rapd3 Redis → hub | A "create or bring up to date" message per record on the `records` stream | P 3.1; ADR 0003 |
| Authenticator → hub (sign-in) | OpenID Connect sign-in for people, through the Authenticator's own provider (ADR 0010; before 2026-12-03, Auth0, which stays possible by configuration). This is the only OAuth in the picture; service-to-service calls use tokens or API keys | P 3.1 |
| Hub ↔ workers | Through Redis. An idle worker says so on its own `worker-events:<worker>`; the hub assigns it a job on the worker's own stream, which it reads with a blocking `XREADGROUP` (revised 2026-12-02). Claims, progress, the result summary and failures go back on that stream, and the worker acknowledges a job only when the hub confirms the result is recorded (ADR 0014); a heartbeat key with a short expiry shows the worker is alive; a cancel arrives on the worker's own control stream. Each worker has its own Redis user limited by ACL to those keys, and no database credentials | P 3.2; ADR 0003 |
| Workers → hub (files) | HTTP upload of the small output files; Redis carries only messages | ADR 0003 |
| Image files → workers | Read in place from a named storage location | P 3.2 |
| Hub → web page, `rapd3 watch`, agents | Server-Sent Events, which the hub serves from its ordered event log; a client resumes with the last event id it saw. People never connect to Redis | P 3.4; ADR 0003 |
| Hub → shared record | MongoDB writes through `rapd3-mongo`; others read only | P 3.4; ADR 0001 |
| Hub → NE-CAT systems | The hub writes every event to the `events` stream. From M6, remote reads it with its own consumer group and read-only user and filters by session, and remote and necat-stats read the shared record. No publisher in phase 1 (*decided 2026-12-05*; P 8.1, decision 25; ADR 0013) | P 3.4; ADR 0003 |

## 3. How results reach NE-CAT's other systems

**Today, in RAPD 2.** The process is `rapd.control`. When a pipeline result arrives the controller passes it to the remote adapter (`src/sites/site_adapters/necat_remote.py`, loaded by `init_remote_adapter` in `src/control/controller.py`). The adapter does three things:

1. Publishes on remote's Redis with pub/sub: indexing results on `image_stats_<beamline>`, integration results on `run_stats_<beamline>`.
2. Writes the same summaries into remote's MongoDB (`autoindex_data`, `integration_data`).
3. Copies each result's archive files into the user's process directory under the session's file space, and appends their checksums to `SHA1SUMS` there.

Separately, the controller publishes every result on RAPD's own Redis channel `RAPD:RESULT:GENERIC` for RAPD 2's web backend.

**In rapd3.**

| RAPD 2 | rapd3 |
|---|---|
| Redis pub/sub from inside `rapd.control` | Outside systems follow rapd3's `events` stream directly with their own consumer group (ADR 0013). A publisher in a site package is kept for a system that cannot read a stream; phase 1 has none |
| Writes to remote's MongoDB | The shared record, which remote reads (ADR 0001) |
| `RAPD:RESULT:GENERIC` for the web page | Server-Sent Events from the hub, which follows its own event log |
| Archive copy into the user's process directory | The NE-CAT copier in `rapd3-necat`, which follows the `events` stream and copies each finished result's files with checksums (decided 2026-11-30; P 3.4, built in M4) |

A stream rather than pub/sub lets each consumer keep its own position and catch up after a disconnect; pub/sub drops what is sent while a listener is away.

## 4. Gaps this exposes in the plan

1. **Today's listeners use pub/sub.** Whatever consumes `image_stats_*` and `run_stats_*` subscribes to channels. *Resolved 2026-12-05 (ADR 0013):* a search of NE-CAT's repositories found the readers are remote (which reads RAPD 2's MongoDB for its cards; its live re-emit is unused by its page), the older remote1_ui (deployment unknown) and necat-stats; no collection software reads RAPD output. rapd3 writes nothing in RAPD 2's shapes. remote and necat-stats read rapd3's events and shared record from M6; remote1_ui is not a receiver in phase 1.
2. **The archive copy had no home.** *Resolved 2026-11-30:* a copier in `rapd3-necat`, a second consumer of the event stream, does it, and is the only component with write access to users' file space (P 3.4).

## 5. How new and more complex workflows fit

Four levels, of which only the last touches the core (D 5.1, 5.2, 5.5, 5.9, 5.10).

| What is new | What is added | Core change |
|---|---|---|
| A program | A wrapper | No |
| A new way to answer an existing question | A pipeline folder, found by Python entry point; its input schema generates the request form and the agent's tool | No |
| A step that follows another | A planner rule: when a job of one question succeeds and a condition holds, create another job | No, if rules stay data |
| A new question | A new summary shape in the contract | Yes |

A workflow is split two ways. Steps that share a work directory and finish together belong inside one pipeline. Steps that need another kind of machine, can fail on their own, or are worth a result of their own are separate jobs linked by planner rules; each then has its own outcome, time limit, routing and lineage.

The cases after phase 1 fit this: several integration pipelines per run as extra `reduce` jobs that wait for the standard one; best-dataset choice and joining small datasets as dataset groups with a `combine` job; structure solution as rules on the project's fields and on `assess` cell matches; fragment screening as one `reduce` and one `fit-ligand` per dataset in a project's group.

Where the design is thin:

1. **How much a planner rule can say is not specified.** "When X succeeds, create Z" covers the cases above. Waiting for all members of a group, retrying with other settings ("if the reference model fails, try the predicted one"), and campaign-wide steps may not fit rules kept as data. Deciding early whether rules stay data or become small Python plugins, discovered like pipelines, would avoid a rewrite. *Decided 2026-12-01: Python plugins (ADR 0004).*
2. **The six questions are a deliberate narrow point.** Consumers read only the common summary, which is what keeps the web page free of per-pipeline code. A result that fits none of the six, such as a substructure search or a ranking of a fragment campaign, needs a contract change and a core release.
3. **One job per machine** bounds fan-out. A screening campaign's many DIMPLE runs go only as fast as there are machines taking `fit-ligand`.
4. **Display.** A new pipeline gets a page from generic display blocks. Anything richer is web-page work.

### 5.1 Extending rapd3, with xia2.multiplex as the worked example

![Where rapd3 is extended, xia2.multiplex on a dataset group, what later workflows add, and four decisions](figures/rapd3-extending.png)

The figure is drawn by `figures/make_extending_figure.py`.

**xia2.multiplex needs no core change.** The `combine` question's summary already holds the members used, each one's standing, merged statistics and clusters (D 5.1), which is what xia2.multiplex reports. What is added:

- two wrappers, for xia2 with DIALS and for xia2.multiplex;
- two pipelines: `reduce-xia2`, which answers `reduce`, and `combine-multiplex`, which answers `combine`;
- two planner rules: a run in a group also gets a `reduce-xia2` job, and each member's success starts a `combine-multiplex` job.

xia2.multiplex reads DIALS integrated files, or XDS `INTEGRATE.HKL` after conversion, and needs no reference model (R 7.2). It filters unit cells against the median, settles symmetry and the indexing ambiguity with cosym, can reject datasets or image groups by ΔCC½, clusters by cell and by intensity with completeness and multiplicity gates, and writes a merged MTZ per cluster with an HTML report and a JSON file (R 7.2). The dendrogram and the per-cluster table travel as display blocks; choosing a cluster is a person's call or a rule's, and the chosen merge goes on to `solve` or `fit-ligand`. `combine-mxi` stays the fast answer that updates as members arrive. At Diamond, xia2 then xia2.multiplex took a median of 222.5 s from the end of a collection (R 5.3.6), so with one job per machine the multiplex jobs for a busy group would queue behind each other.

**The later workflows.** Section 3 of the figure marks what each one needs. Five fit without a core release. Three need a new question, and so a contract change: ranking a fragment campaign, experimental phasing if it is ever wanted (R 11.1, decision 13), and processing during collection, which needs a new kind of signal as well (R 11.1, decision 12). Marking processing during collection as a core change is my inference.

**Decisions that make extending cheaper.** Each answers one of the thin points above. P1 and P2 were decided on 2026-12-01 (ADR 0004, ADR 0005). P4, and P3's format, were decided on 2026-12-02 (`rapd3-result-summary.md`, ADR 0008); whether multiplex uses mxi's members still waits for M0 item (e).

- **P1. Planner rules as small Python plugins, found like pipelines (decided, ADR 0004).** Rules kept as data cannot wait for a group's members, retry with other settings, or act on a whole campaign. Plugins can. This is the half-filled mark on multiplex, molecular replacement and campaign ranking.
- **P2. Limit a group's combine jobs by the machines free to run them (decided, ADR 0005).** Not a hard limit of one. At most one combine job per group and pipeline waits in the queue; a member that arrives while it waits joins it instead of adding another. Several can run at once: whenever a worker that takes the combine pipeline and has its programs is idle, the waiting job starts, even if an earlier combine for the group is still running. So a quiet pool merges each new member as it arrives, and a busy one merges several members at a time. Combine jobs rank below a run's standard `reduce`, so a large group cannot hold back the next dataset's answer, and a site may set a ceiling per group. The hub applies this as a rule of the queue, so every combine pipeline gets it (ADR 0004). An earlier combine still running is left to finish; the group's summary shows the finished result that covers the most members.
- **P3. One hand-over format for unmerged intensities, with converters.** Members are handed to `combine` in one format, and a converter turns mxi's output into what xia2.multiplex reads (R 5.3.7, consequence 3). Multiplex could then run on the standard reductions without a second `reduce-xia2` job for every run. Whether the merge is as good from mxi's integration as from DIALS's is untested. M0 item (e) of the phase 1 plan compares the two routes, and P3 stays a proposal until it has (decided 2026-12-01). *Format decided 2026-12-02:* the `unmerged` file role is an unmerged, scaled, multi-record MTZ with batches, made by the producing wrapper (ADR 0008).
- **P4. Questions as versioned entries in the contract.** *Decided 2026-12-02* (`rapd3-result-summary.md` section 1): summaries are versioned Pydantic models checked by the hub, and a new question is a contract release. A new question then costs a contract version, its summary definition and its own view. Until it has a view, its results show through the generic display blocks, and the hub treats its summary as opaque data checked against the published definition.
