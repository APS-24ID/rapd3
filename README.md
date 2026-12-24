# rapd3

rapd3 is a rebuild of RAPD, the software that processes macromolecular crystallography data automatically as it is collected. It is built as a set of smaller packages that install with `pip`. A computer joins the processing pool with a one-time token and one command, with no cluster manager.

**Status:** in development, and on trial at NE-CAT beside RAPD 2, which stays in production. The hub, workers, website, outlet and command line work, with pipelines for snapshots and reduction (mxi) and for DIMPLE. NE-CAT's sender is running; its connector is written but not yet run against NE-CAT's own records, and its copier is switched off. Signing in is built but not yet on. The package for AI agents is still to come. [Where each milestone stands](docs/research/rapd3-phase1-plan.md#51-where-each-milestone-stands-2026-12-24) has the detail.

## Phase 1 goals

- Records of users, groups, sessions, projects and samples. These are owned by rapd3, can be fed from a facility's own systems, and can be created and edited in rapd3.
- A simple way to run jobs on a mix of computers, each set aside for particular kinds of work.
- Reduction with [mxi](https://github.com/APS-24ID/mxi), aiming for a result within 30 seconds of the data being ready, followed by a full DIMPLE run as fast as possible.
- Results broadcast to whatever is listening, while processing runs and when it finishes.
- Processing tools rebuilt from RAPD 2's wrapping of crystallography programs, made robust and fast.

## Packages

| Package | Path | What it holds |
| --- | --- | --- |
| `rapd3` | [packages/rapd3](packages/rapd3) | The contract, hub, worker, shared runner, planner, message layer, outlet, command line and website |
| `rapd3-pipelines` | [packages/rapd3-pipelines](packages/rapd3-pipelines) | Wrappers around crystallography programs, and the pipelines built from them |
| `rapd3-mongo` | [packages/rapd3-mongo](packages/rapd3-mongo) | Empty. The outlet once planned here is `rapd3 outlet`, in `rapd3` (ADR 0016) |
| `rapd3-agent` | [packages/rapd3-agent](packages/rapd3-agent) | Not written yet: the MCP server and JSON command line for AI agents |
| `rapd3-necat` | [sites/necat](sites/necat) | NE-CAT's site package: the sender, the connector to the Authenticator, and the copier |

## Development

The repository is a [uv](https://docs.astral.sh/uv/) workspace. The hub's tests start their
own MongoDB and fail without `mongod` on the PATH (see
[packages/rapd3](packages/rapd3/README.md#mongodb-on-one-machine)). The message layer's
Redis tests are skipped without `redis-server`, and those through Sentinel without
`redis-sentinel`. With uv installed:

```bash
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

`uv build --all-packages` builds a wheel and source archive for every package. Python 3.11 or later is required.

The website is built apart, with Node ([web/README.md](web/README.md)). For a `rapd3` wheel with the website in it, build that first, then run `RAPD3_REQUIRE_WEB=1 uv build --package rapd3`, which refuses to go on without it.

## Documents

| Document | What it covers |
| --- | --- |
| [packages/rapd3](packages/rapd3/README.md) | The hub, workers, message layer, outlet and commands, as they are |
| [Running rapd3 as services](docs/deploy.md) | Installing it on machines that keep it running, upgrading it and moving the hub |
| [Writing a connector](docs/connector.md) | Joining rapd3 to the system a site keeps its people and samples in |
| [Glossary](GLOSSARY.md) | rapd3's terms |
| [Decisions](docs/adr) | The architecture decision records |

## Planning documents

These record the design as it was worked out, with dated notes where it has changed since.

| Document | What it covers |
| --- | --- |
| [What rapd3 should do](docs/research/rapd3-what-it-does.md) | Requirements, production usage of RAPD 2, and the decisions taken |
| [Design](docs/research/rapd3-rebuild.md) | Hub, workers, tools and packages, and what to reuse from RAPD 2 |
| [Phase 1 plan](docs/research/rapd3-phase1-plan.md) | What gets built first, milestones, effort, and open decisions |
| [Phase 1 components](docs/research/rapd3-phase1-components.md) | The phase 1 components, how each connects to the others, how results reach NE-CAT's systems, and how new workflows fit |
| [Redis signalling](docs/research/rapd3-redis-signalling.md) | The messages between rapd3's processes, and what happens when Redis is away or its master changes |
| [What a result holds](docs/research/rapd3-result-summary.md) | Summaries, file roles, display blocks, provenance and the ledger |
| [The sample sheet](docs/research/rapd3-sample-sheet.md) | Entering projects, pucks and samples, by spreadsheet or on the website |
| [The website](docs/research/rapd3-web-design.md) | Its pages, live updates and sign-in |
| [People and samples](docs/research/rapd3-people-and-samples.md) | How the Authenticator, remote and RAPD 2 keep groups, sessions, projects and samples today, and rapd3's records of them |

Code paths cited as `src/...`, and the `docs/` files the first two cite that are not here, are in the RAPD 2 or mxi repositories.

## Licence

MIT. See [LICENSE](LICENSE).
