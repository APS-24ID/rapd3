# rapd3-pipelines

Wrappers around crystallography programs, and the pipelines built from them.

Part of [rapd3](https://github.com/APS-24ID/rapd3). See the
[phase 1 plan](../../docs/research/rapd3-phase1-plan.md), section 3.5.

- A **wrapper** knows one program: its command line, how to read what it writes for
  machines, how to ask its version, and how it fails. It starts the program only
  through rapd3's runner, which records every call.
- A **pipeline** answers one question with wrappers and returns that question's
  summary, display blocks and files. It is found through the `rapd3.pipelines` entry
  point.

## `mxi` (wrapper)

`rapd3_pipelines.wrappers.mxi`. Runs mxi's steps one at a time (`import`, `find`,
`index`, `refine`, `integrate`, `symmetry`, `scale`, `export`, then `merge`), as
`mxi process` chains them, and reads each step's figures and tables from the
`summary` group mxi writes into its `.rflx`, never from printed tables. Needs mxi
1.3.5 or later.

## `mxi-reduce` (pipeline, question `reduce`, summary `reduce/1`)

```bash
rapd3 run mxi-reduce --master /data/sample_1_master.h5 --workdir /scratch/job1 --gpu
rapd3 describe mxi-reduce
```

- By default the resolution limit is where CC½ falls to 0.3 (`mxi scale
  --d-min-auto`), so the merged data DIMPLE receives stop where the data do. The
  setting `resolution_rule=none` keeps mxi's own default, to the detector's edge, and
  `d_min` requests a limit.
- Other settings: `gpu`, `cc_half_limit`, `space_group`, `cell`, `anomalous` and
  `free_fraction`. `rapd3 describe mxi-reduce` lists them with their defaults.
- Files: `merged` (`merged.mtz`, with `FreeR_flag` from `mxi merge`), `unmerged`
  (`scaled.mtz`) and `log` (every step's log in one file).
- A partial summary is sent after indexing, integration and scaling.
- A step that stops with mxi's own message is the crystal's answer: a `negative`
  result, with the summary filled as far as the job got (`could_not_index`,
  `could_not_integrate` and so on). mxi killed by a signal, or a step that is not the
  crystal's fault, is a `failed` job.

The tests run against a stand-in mxi that writes the summary group recorded from a
real mxi 1.3.5 run (`tests/data/mxi-1.3.5-summary.h5`), so they need neither mxi nor
data.

## `dimple` (wrapper)

`rapd3_pipelines.wrappers.dimple`. Runs DIMPLE and reads `dimple.log`, which DIMPLE
writes for configparser, section by section: never the printed screen. CCP4's
programs need CCP4's environment, not only its folder on the PATH; when `$CCP4` is
not set, the wrapper takes the environment from the `ccp4.setup-sh` beside the
`dimple` it finds, so a worker started by `rapd3 service` runs it too. DIMPLE's
errors "No phaser solution" and "Model too big to fit in the unit cell" are the
crystal's answer; any other is a failure.

## `dimple-refine` (pipeline, question `fit-ligand`, summary `fit-ligand/1`)

```bash
rapd3 process /data/sample_1_master.h5 --model apo.cif     # mxi-reduce, then this
rapd3 refine <reduction job or result> --model apo.cif
rapd3 describe dimple-refine
```

- Reads no images. It `needs` the `merged` file of a reduction's result and a model,
  a project file (PDB or mmCIF).
- DIMPLE runs with its normal refinement: rigid body, 4 jelly-body and 8 restrained
  cycles, molecular replacement when R stays above 0.4 (`mr_when_r`, `jelly_cycles`,
  `restr_cycles`, `blob_search`).
- It keeps the reduction's own free-R flags (`dimple -R -`; mxi marks the test set
  0, as CCP4 does), so the summary's free set is `fresh`: not matched to the model.
  Without `-R -` DIMPLE replaces the flags with its own. A project's reference free
  set (decision 31) comes later.
- The summary: how the model was placed (rigid body or molecular replacement, and
  by what), R and R-free before and after, RMSDs, cycles, REFMAC's version, and each
  blob find-blobs reports, measured here with gemmi: its peak in the mFo–DFc map in
  σ, its volume, and the three residues nearest it, waters left out. Nothing says
  whether a ligand is bound.
- Files: `model` (`final.mmcif`), `map_coefficients` (`final.mtz`, with FWT/PHWT and
  DELFWT/PHDELWT) and `log` (DIMPLE's output and every program's log in one file).

The tests run against a stand-in DIMPLE that writes DIMPLE's log format, a small
model and a map with gemmi (`tests/data/fake_dimple.py`), so they need neither CCP4
nor data.

