# rapd3

Core of rapd3: the contract, hub, worker, shared runner, command line and web page.

Part of [rapd3](https://github.com/APS-24ID/rapd3). Most of it is not written yet.

## `rapd3 worker benchmark`

Times the processing chain on one NXmx dataset on this machine: `mxi process`, then
`mxi merge`, then DIMPLE. It also hashes every file of the dataset with sha256, which
the worker will do alongside the first job. This is item M0(a) of the
[phase 1 plan](../../docs/research/rapd3-phase1-plan.md). Later, a worker sends the
hub the same report when it joins (decision 24).

```bash
rapd3 worker benchmark /data/sample_1_master.h5 --model model.pdb --hash-alongside
```

- Each pass runs in its own folder in a scratch area, so nothing is written beside the data.
- `--modes cpu,gpu` (the default) runs mxi with and without `--gpu`. `--repeat N`
  runs each mode N times. The first pass reads the files from disk, and later passes
  may find them in the cache.
- DIMPLE runs only if a model is given with `--model` and `dimple` is on the `PATH`.
  Otherwise the report says it was skipped, and why.
- The merged MTZ is checked for free-R flags when gemmi is installed.
- The report is written as JSON (kind `benchmark`, version 1) and printed as a table.
  The table gives each mxi step's time, the time to a merged MTZ against the
  30-second target, the whole chain, and the hashing.

If a step fails, the table gives the reason mxi printed, for example that Metal on
Apple GPUs reads only 16-bit frames.
