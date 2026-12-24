# Tests that need real data run on a self-hosted GitHub runner at NE-CAT

*Decided by the maintainer on 2026-12-04. Settles item 7 of section 8.2 in `docs/research/rapd3-phase1-plan.md`; recorded there as decision 22 and in section 3.5. Amended 2026-12-06 (decision 34): the runner never shares a production machine.*

_Not yet built (2026-12-24): there is no such runner, manifest or fast set._

Tests that need neither data nor crystallography programs run on GitHub's own machines for every pull request. Tests that need both run on a GitHub self-hosted runner at NE-CAT, registered through a runner group limited to `APS-24ID/rapd3`. Because the repository is public, the runner is protected:

- Its jobs run only on `push` to the repository, in the merge queue, and when a maintainer starts them by hand. They never run on `pull_request` from a fork or on `pull_request_target`. Runs by outside contributors need approval.
- Each job runs in a fresh container, with the dataset cache mounted read-only, no credentials for NE-CAT's systems, and no route to the beamline networks.
- The programs come from a private image built and kept at NE-CAT, because CCP4's and XDS's licences forbid redistribution. The image's tag names the program versions, and each run records them.

The runner has its own GPU machine of the same class as the production mxi worker, so that its timings predict production. It holds no worker credentials and mounts no beamline storage; its only data is the read-only dataset cache. It is required from the start of M1. Until it exists, the merge queue requires only the hosted tests, and the maintainer runs the fast set by hand on a development machine before merging and records that in the pull request. *Amended 2026-12-06:* the runner was to share the production mxi machine until a second GPU machine existed, yielding to production jobs from M5. A review found that the host itself holds a worker's credentials and mounts beamline storage with users' data, that queued code from a fork would run there, and that a CI job already running would delay a production answer.

The reference set is public NXmx datasets with deposited structures, plus a few datasets NE-CAT staff collected on test crystals. It never includes a user's data. Each dataset has a model and expected answers within stated tolerances. A manifest in the repository lists each dataset's URL and sha256; NE-CAT's own datasets appear there by checksum only, with their location in the runner's local configuration. A **fast set** of cut-down datasets must pass in the merge queue before anything merges into `main`. The **full set**, including a negative case and step timings, runs nightly and before each release. A failure opens a `data-regression` issue, which blocks a release but not a merge. When the runner is down, a repository admin may merge past the queue, which GitHub records, with the reason given in the pull request.

## Why

The tests that matter most for robustness need real data and licensed programs, and NE-CAT already runs CI machines that have both. A self-hosted runner keeps one CI system beside the code, with results where the change is reviewed. The fork risk that makes GitHub advise against self-hosted runners on public repositories is closed by never running a fork's code before a maintainer queues it, and by giving the container nothing worth taking.

## Considered Options

- **Mirror the code to NE-CAT's GitLab and run the tests there.** The fallback. It needs a paid GitLab feature or a token-holding push from GitHub, and it puts failures in a second system.
- **GitHub's own machines with data downloaded each run.** Rejected. The licensed programs cannot be installed there, mxi needs a GPU, and each run would download several GB.
- **Data tests advisory only.** Rejected. A change could break real processing without anyone noticing until the nightly run, and the merge queue tests the exact commit that lands.

## Consequences

- NE-CAT provides a GPU machine for the runner alone, listed in M0(d).
- One runner is a single point of failure for merges until a second is registered. The admin override and an issue raised after a day offline cover it meanwhile.
- The private image must be rebuilt when a program is upgraded, and its versions should match the site minimum versions the hub enforces (ADR 0006).
- A fork's pull request gets only the hosted tests until a maintainer queues it or pushes its branch into the repository.
- macOS and CPU-only data tests are not in phase 1. Personal installations are covered by the hosted tests.
