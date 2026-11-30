# RAPD 3 phase 1: components and how they connect

*Written 2026-11-30 from `rapd3-phase1-plan.md` (cited as P), `rapd3-rebuild.md` (cited as D) and ADR 0002, with RAPD 2's current behaviour read from its repository. It adds no decisions. Where it finds a gap in the plan, section 4 says so.*

Code paths cited as `src/...` refer to the RAPD 2 repository.

---

## 1. Components

```mermaid
flowchart TB
  classDef core fill:#EEEDFE,stroke:#534AB7,color:#3C3489
  classDef site fill:#E1F5EE,stroke:#0F6E56,color:#085041
  classDef outside fill:#F1EFE8,stroke:#5F5E5A,color:#444441

  redisIn["NE-CAT Redis<br/>image and run streams"]:::outside
  authn["Authenticator<br/>remote's records"]:::outside
  auth0["Auth0<br/>people sign in"]:::outside

  sender["NE-CAT sender<br/>signals data ready"]:::site
  adapter["NE-CAT adapter<br/>feeds records"]:::site
  cli["rapd3 process / watch<br/>command line"]:::core

  subgraph hub["Hub: HTTP API, private SQLite store"]
    records["Records<br/>people, samples"]
    queue["Job queue<br/>kinds, labels"]
    planner["Planner<br/>mxi → DIMPLE"]
    events["Event log<br/>replayable"]
  end
  class hub core

  subgraph pool["Worker pool: one job per machine"]
    reduce["Worker · reduce<br/>mxi-reduce → mxi"]:::core
    ligand["Worker · fit-ligand<br/>dimple-refine → dimple"]:::core
  end

  storage["Image files<br/>one named storage location"]:::outside
  web["Web page, agents"]:::core
  shared["Shared record<br/>rapd3-mongo → MongoDB"]:::core
  publisher["NE-CAT publisher<br/>SSE in, Redis out"]:::site
  redisOut["NE-CAT Redis<br/>results"]:::outside
  remote["remote<br/>shows results"]:::outside
  collection["Collection software"]:::outside

  redisIn -- "Redis XREADGROUP,<br/>own consumer group" --> sender
  authn -- "HTTP + API key,<br/>polled" --> adapter
  sender -- "HTTP POST: data ready" --> hub
  adapter -- "HTTP: create or update" --> hub
  cli -- "HTTP; SSE for watch" --> hub
  auth0 -- "OIDC sign-in" --> hub
  hub <-- "HTTP long-poll claim,<br/>heartbeat, result upload" --> pool
  storage -- "read in place" --> pool
  hub -- "SSE" --> web
  hub -- "MongoDB write" --> shared
  hub -- "SSE, resumes by event id" --> publisher
  publisher -- "Redis stream" --> redisOut
  redisOut --> collection
  redisOut --> remote
  shared -- "MongoDB read" --> remote
```

Purple is the public core (`APS-24ID/rapd3`), green is the private NE-CAT site package (`rapd3-necat`), grey is outside RAPD 3.

## 2. Connections

| From → to | Method | Source |
|---|---|---|
| Beamline Redis → sender | Redis streams read under the sender's own consumer group, so RAPD 2's monitors keep their messages | D 5.5, D 8.2; `src/sites/necat.yaml` stream settings |
| Sender, command line → hub | One HTTP operation: "this dataset is complete" | P 3.3; D 5.5 |
| Authenticator → adapter | The Authenticator's service HTTP interface, which is guarded by an API key (`x-api-key`), read on a timer. Reading its database directly is the alternative; the choice is open (P 8.2, item 2) | P 3.1 |
| Adapter → hub | HTTP "create or bring up to date" per record type | P 3.1 |
| Auth0 → hub | OpenID Connect sign-in for people. This is the only OAuth in the picture; service-to-service calls use tokens or API keys | P 3.1 |
| Hub ↔ workers | HTTP: a claim that waits up to half a minute (long polling), heartbeats, result upload. Workers hold a token, not database or Redis credentials | P 3.2; ADR 0002 |
| Image files → workers | Read in place from a named storage location | P 3.2 |
| Hub → web page, `rapd3 watch`, agents | Server-Sent Events from the ordered event log; a client resumes with the last event id it saw | P 3.4; D 5.3 |
| Hub → shared record | MongoDB writes through `rapd3-mongo`; others read only | P 3.4; ADR 0001 |
| Hub → publisher → NE-CAT systems | The publisher follows the hub's events over SSE and writes them to a Redis stream | P 3.4; ADR 0002 |

## 3. How results reach NE-CAT's other systems

**Today, in RAPD 2.** The process is `rapd.control`. When a pipeline result arrives the controller passes it to the remote adapter (`src/sites/site_adapters/necat_remote.py`, loaded by `init_remote_adapter` in `src/control/controller.py`). The adapter does three things:

1. Publishes on remote's Redis with pub/sub: indexing results on `image_stats_<beamline>`, integration results on `run_stats_<beamline>`.
2. Writes the same summaries into remote's MongoDB (`autoindex_data`, `integration_data`).
3. Copies each result's archive files into the user's process directory under the session's file space, and appends their checksums to `SHA1SUMS` there.

Separately, the controller publishes every result on RAPD's own Redis channel `RAPD:RESULT:GENERIC` for RAPD 2's web backend.

**In RAPD 3.**

| RAPD 2 | RAPD 3 |
|---|---|
| Redis pub/sub from inside `rapd.control` | The NE-CAT publisher, a separate long-running program in `rapd3-necat` that follows the hub's event stream and writes a Redis stream (ADR 0002) |
| Writes to remote's MongoDB | The shared record, which remote reads (ADR 0001) |
| `RAPD:RESULT:GENERIC` for the web page | Server-Sent Events from the hub |
| Archive copy into the user's process directory | Not in the plan (section 4) |

A stream rather than pub/sub lets each consumer keep its own position and catch up after a disconnect; pub/sub drops what is sent while a listener is away.

## 4. Gaps this exposes in the plan

1. **Today's listeners use pub/sub.** Whatever consumes `image_stats_*` and `run_stats_*` subscribes to channels. Either the publisher also publishes on those channels in their current shape, or those consumers move to the stream. Which systems they are is open item P 8.2, item 3.
2. **The archive copy has no home.** No phase 1 component copies results into users' process directories. If users rely on finding them there, something in `rapd3-necat` must do it, most naturally a second consumer of the event stream. It needs write access to users' file space, which no other RAPD 3 component has.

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

1. **How much a planner rule can say is not specified.** "When X succeeds, create Z" covers the cases above. Waiting for all members of a group, retrying with other settings ("if the reference model fails, try the predicted one"), and campaign-wide steps may not fit rules kept as data. Deciding early whether rules stay data or become small Python plugins, discovered like pipelines, would avoid a rewrite.
2. **The six questions are a deliberate narrow point.** Consumers read only the common summary, which is what keeps the web page free of per-pipeline code. A result that fits none of the six, such as a substructure search or a ranking of a fragment campaign, needs a contract change and a core release.
3. **One job per machine** bounds fan-out. A screening campaign's many DIMPLE runs go only as fast as there are machines taking `fit-ligand`.
4. **Display.** A new pipeline gets a page from generic display blocks. Anything richer is web-page work.
