# RAPD 3

RAPD 3 is a planned rebuild of RAPD, the software that processes macromolecular crystallography data automatically as it is collected. RAPD 3 is built as a set of smaller packages that install with `pip`. Adding a computer to the processing pool takes one command, with no cluster manager.

**Status:** planning. There is no code yet. RAPD 2 stays in production at NE-CAT while RAPD 3 is built alongside it.

## Phase 1 goals

- Records of users, groups, sessions, projects and samples. These are owned by RAPD 3, can be fed from a facility's own systems, and can be created and edited in RAPD 3.
- A simple way to run jobs on a mix of computers, each set aside for particular kinds of work.
- Reduction with [mxi](https://github.com/APS-24ID/mxi), aiming for a result within 30 seconds of the data being ready, followed by a full DIMPLE run as fast as possible.
- Results broadcast to whatever is listening, while processing runs and when it finishes.
- Processing tools rebuilt from RAPD 2's wrapping of crystallography programs, made robust and fast.

## Planning documents

| Document | What it covers |
| --- | --- |
| [What RAPD 3 should do](docs/research/rapd3-what-it-does.md) | Requirements, production usage of RAPD 2, and the decisions taken |
| [Design](docs/research/rapd3-rebuild.md) | Hub, workers, tools and packages, and what to reuse from RAPD 2 |
| [Phase 1 plan](docs/research/rapd3-phase1-plan.md) | What gets built first, milestones, effort, and open decisions |
| [Phase 1 components](docs/research/rapd3-phase1-components.md) | The phase 1 components, how each connects to the others, how results reach NE-CAT's systems, and how new workflows fit |
| [People and samples](docs/research/rapd3-people-and-samples.md) | How the Authenticator, remote and RAPD 2 keep groups, sessions, projects and samples today, and RAPD 3's records of them |

Code paths cited as `src/...` in these documents refer to the RAPD 2 repository.
