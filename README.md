# rapd3

rapd3 is a planned rebuild of RAPD, the software that processes macromolecular crystallography data automatically as it is collected. rapd3 is built as a set of smaller packages that install with `pip`. Adding a computer to the processing pool takes one command, with no cluster manager.

**Status:** the plan is settled and building has begun; nothing is usable yet. RAPD 2 stays in production at NE-CAT while rapd3 is built alongside it.

## Phase 1 goals

- Records of users, groups, sessions, projects and samples. These are owned by rapd3, can be fed from a facility's own systems, and can be created and edited in rapd3.
- A simple way to run jobs on a mix of computers, each set aside for particular kinds of work.
- Reduction with [mxi](https://github.com/APS-24ID/mxi), aiming for a result within 30 seconds of the data being ready, followed by a full DIMPLE run as fast as possible.
- Results broadcast to whatever is listening, while processing runs and when it finishes.
- Processing tools rebuilt from RAPD 2's wrapping of crystallography programs, made robust and fast.

## Packages

| Package | Path | What it holds |
| --- | --- | --- |
| `rapd3` | [packages/rapd3](packages/rapd3) | The contract, hub, worker, shared runner, command line and web page |
| `rapd3-pipelines` | [packages/rapd3-pipelines](packages/rapd3-pipelines) | Wrappers around crystallography programs, and the pipelines built from them |
| `rapd3-mongo` | [packages/rapd3-mongo](packages/rapd3-mongo) | The outlet: writes, from rapd3's MongoDB database, the records NE-CAT's remote system reads (ADR 0015) |
| `rapd3-agent` | [packages/rapd3-agent](packages/rapd3-agent) | The MCP server and JSON command line for AI agents |
| `rapd3-necat` | [sites/necat](sites/necat) | NE-CAT's site package: sender, Authenticator adapter, copier and reference consumer |

## Development

The repository is a [uv](https://docs.astral.sh/uv/) workspace. With uv installed:

The hub's tests start their own MongoDB, so `mongod` must be on the PATH (see
[packages/rapd3](packages/rapd3/README.md#mongodb-on-one-machine)); the message
layer's Redis tests are skipped without `redis-server`.

```bash
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

`uv build --all-packages` builds a wheel and source archive for every package. Python 3.11 or later is required.

## Planning documents

| Document | What it covers |
| --- | --- |
| [What rapd3 should do](docs/research/rapd3-what-it-does.md) | Requirements, production usage of RAPD 2, and the decisions taken |
| [Design](docs/research/rapd3-rebuild.md) | Hub, workers, tools and packages, and what to reuse from RAPD 2 |
| [Phase 1 plan](docs/research/rapd3-phase1-plan.md) | What gets built first, milestones, effort, and open decisions |
| [Phase 1 components](docs/research/rapd3-phase1-components.md) | The phase 1 components, how each connects to the others, how results reach NE-CAT's systems, and how new workflows fit |
| [People and samples](docs/research/rapd3-people-and-samples.md) | How the Authenticator, remote and RAPD 2 keep groups, sessions, projects and samples today, and rapd3's records of them |

Code paths cited as `src/...` in these documents refer to the RAPD 2 repository.

## Licence

MIT. See [LICENSE](LICENSE).
