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

**Display blocks** hold what the summary does not: figures image by image, how the symmetry
was chosen, twinning, R by cycle. They are extras. Some come from what a program only prints,
so `plots.gather` makes each on its own and leaves out one that cannot be made: a log in an
unexpected form loses a block, never the result. The text block "Worth noticing" has a line
for each thing the program itself found that a person should see, made by a fixed rule from
figures it wrote.

| Pipeline | Blocks |
|---|---|
| `mxi-reduce` | spots, scale and I/σ(I) by image; the cell over the scan |
| `mxi-characterise` | spots by resolution, a line for each wedge; ice rings, and a wedge that needed a longer cell limit |
| `rapd-integrate` | XDS's scale, strong spots and mosaicity by image; R by batch; the L-test; symmetry elements and screw axes |
| `dials` | strong pixels, I/σ(I), profile fit and prediction error by image; symmetry elements and screw axes |
| `xia2` | the last three of those by image; Xtriage on twinning and ice |
| `autoproc` | symmetry elements; spots, and those where ice diffracts; its warnings of programs newer than it was tested with |
| `dimple-refine` | R and R-free by cycle |
| `sherd-place` | whether the model fits; R by cycle; what sherd makes of every site |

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
  `could_not_integrate` and so on). So is finding no spots (`no_diffraction`), or no
  signal after scaling (`no_signal`). mxi killed by a signal, images it cannot read, or a
  step that is not the crystal's fault, is a `failed` job.
- Frames of more than 16 bits are searched for spots and integrated on the CPU, even
  with `gpu`.

The tests run against a stand-in mxi that writes the summary group recorded from a
real mxi 1.3.5 run (`tests/data/mxi-1.3.5-summary.h5`), so they need neither mxi nor
data.

## `mxi-characterise` (pipeline, question `characterise`, summary `characterise/1`)

Run on each snapshot a sender signals as complete, by the planner rule
`characterise-when-complete`
([ADR 0018](../../docs/adr/0018-a-snapshot-is-characterised-at-the-angles-the-collection-used.md)).
`rapd3 describe mxi-characterise` lists its settings.

- The angles come from the `wedges` setting, as the sender gave them. Without it, the
  master file's are used, a two-image master being read as a pair 90° apart;
  `angles_from` says which.
- Each wedge is indexed on its own, again with longer cell edges if few spots index. The
  lattice is that of the wedge with the most spots indexed, and must index at least half
  of them (`min_fraction`).
- The summary: each image's angle, spots and spots indexed; the cell, its Bravais lattice
  and the others it fits; and a resolution estimate. There is no space group.
- The strategy ([ADR 0025](../../docs/adr/0025-dials-integrates-a-snapshot-for-its-strategy.md)):
  with a lattice found, DIALS indexes and integrates the images and
  [rapd3-strategy](https://github.com/APS-24ID/rapd3-strategy) plans a native and an
  anomalous collection. It needs `dials.version` and `rapd3-strategy` on the worker's PATH,
  and the `exposure` and `transmission` the sender gave. Without a plan the job still
  succeeds, and `strategy_missing` says why. `strategy` set to false leaves it out.
- `beam_centre` (mm along the detector's fast and slow axes) is where the beam really
  meets the detector, if the image files have it wrong. `hardware` is the beamline's limits;
  those not given are guessed, and named in the strategy's `assumed_limits`. A limit given
  but not yet confirmed is named in `hardware.guessed`: the plan keeps to it, and
  `assumed_limits` still names it.
- A snapshot of one image, which mxi cannot import, is imported by DIALS.
- Each wedge's first image (of at most four) is sent as a PNG, role `other`, shrunk to about
  1,000 pixels wide by the largest count of each block of pixels. Its image block carries the
  spots found (`marks`: indexed or not) and the resolution rings (`rings`), which the page
  draws over it. Pictures are sent with a negative answer too; one that cannot be made is
  left out. `pictures` set to false leaves them all out.
- Negative answers: `no_diffraction`, `too_few_spots` and `could_not_index`. The other file
  is `log`.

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
rapd3 refine <reduction job or result> --model apo.cif --free-set apo-refined.mtz
rapd3 describe dimple-refine
```

- Reads no images. It `needs` the `merged` file of a reduction's result and a model,
  a project file (PDB or mmCIF), and takes a reference free set if given one.
- DIMPLE runs with its normal refinement: rigid body, 4 jelly-body and 8 restrained
  cycles, molecular replacement when R stays above 0.4 (`mr_when_r`, `jelly_cycles`,
  `restr_cycles`, `blob_search`).
- **The free set.** Given a reference free set (decision 31), usually the
  reflections the model was refined against, as MTZ or as mmCIF structure factors
  from the PDB, it takes that set's flags (`free_set.py`). Which value marks the test
  set is read from them: 0 for CCP4's 0 to 19, the rarer of 0 and 1 otherwise
  (PHENIX writes 1; the PDB's `status` 'f' is read as 0). They are rewritten in
  CCP4's convention so that DIMPLE (`-R`) copies them and gives reflections the
  reference lacks, usually those beyond its resolution, flags in the same fraction.
  The summary's free set is `reference`, with the file's sha256 and how many
  reflections were copied and extended. A reference in another point group, or
  with a cell more than 5% away, fails the job before DIMPLE starts.
- **Indexing.** Where the data's point group allows another indexing (in I 2 3,
  h,k,l and −h,−l,−k), a reference indexed the other way would put its flags on
  the wrong reflections. If the reference has amplitudes or intensities, they are
  correlated with the data's in each setting and the reference is reindexed when
  another fits clearly better (by 0.1 or more); the summary's free set says
  `checked`, `reindexed` (with the reindexing) or, without amplitudes, `unchecked`.
  On the insulin data, 9INS's amplitudes correlate 0.918 in the right setting and
  0.595 in the other.
- Without one it keeps the reduction's own flags (`dimple -R -`; mxi marks the
  test set 0, as CCP4 does), so the summary's free set is `fresh`: not matched to
  the model. Without `-R` DIMPLE replaces the flags with its own.
- The summary: how the model was placed (rigid body or molecular replacement, and
  by what), R and R-free before and after, RMSDs, cycles, REFMAC's version, and each
  blob find-blobs reports, measured here with gemmi: its peak in the mFo–DFc map in
  σ, its volume, and the three residues nearest it, waters left out. Nothing says
  whether a ligand is bound.
- Files: `model` (`final.mmcif`), `map_coefficients` (`final.mtz`, with FWT/PHWT and
  DELFWT/PHDELWT) and `log` (DIMPLE's output and every program's log in one file).

## `sherd-place` (pipeline, question `fit-ligand`, summary `fit-ligand/1`)

sherd does what DIMPLE does, by its own methods, and runs beside it to be compared
(ADR 0027). It is NE-CAT's, and not public yet: without it this pipeline is not offered.

- The inputs, summary and files are `dimple-refine`'s, with sherd's own page as the
  `report`. Settings: `mr_when_r`, `blob_z`, `minutes`.
- **Install it in an environment of its own,** from git, so that results name its commit:
  `uv tool install git+ssh://…`. It needs CCP4, which is found as DIMPLE's is.
- `extras["sherd.looks_like"]` is what sherd takes each of the summary's blobs for, in the
  blobs' order.
- **R and R-free** are on all reflections, as REFMAC's are. There is none from before
  refinement: sherd has it only at low resolution.
- **sherd takes ligands out of the model,** and DIMPLE keeps them. To compare the two,
  give a model without any.
- **The free set.** A reference's flags are written into the data (`free_set.flagged`):
  sherd's `--free-mtz` wants a file with amplitudes, and is left out after molecular
  replacement. The reflections the reference lacks get theirs by their index, so the
  few beyond its resolution differ from DIMPLE's.
- sherd exits with 2 when it finished but does not trust the model. That is a result,
  whose first block gives the reasons.

## `find-structure` (pipeline, question `assess`, summary `assess/1`)

Whether a crystal is a structure already solved, asked of its merged intensities (ADR
0030). The hub gives it the candidates: `rapd3`'s README says where they come from.

- It takes a result's `merged` file and any number of models, as `candidate.1`,
  `candidate.2` and so on, with what is known of each in the setting `candidates`.
- Each is laid on the data's lattice in every way that fits, and its intensities where it
  lies in its own cell are compared with the data's at 10 to 3 Å. The correlation is about
  zero for another molecule. It uses gemmi alone: no CCP4, no network.
- The best is chosen from 0.10 (`least`). It is `clear` from 0.30 (`clear`) if it is three
  times (`clear_by`) the best of any other protein.
- The `model` it gives is the entry's without small molecules, which `removed` lists.
  Cofactors, metals, sugars and waters stay; `keep_waters = false` takes the waters out.
- No match is a negative result, `no_known_structure`.

The tests of `dimple-refine` run against a stand-in DIMPLE that writes DIMPLE's log format, a small
model and a map with gemmi (`tests/data/fake_dimple.py`), so they need neither CCP4
nor data.

## Integrations for comparison

`rapd-integrate`, `dials`, `xia2` and `autoproc` answer `reduce` as `mxi-reduce` does, so that a
dataset's integrations can be set side by side
([ADR 0024](../../docs/adr/0024-other-integrations-run-beside-the-standard-one-for-comparison.md)).
A worker takes them only when they are named in `--takes`. rapd3 supplies none of their
programs: `rapd3 worker start` finds what is on the PATH, and says what is missing.

| Pipeline | Needs on the PATH | Time limit |
|---|---|---|
| `rapd-integrate` | `xds_par` (June 2017 or later) with `durin-plugin.so` or `dectris-neggia.so` beside it, or named in `RAPD3_XDS_PLUGIN`; CCP4's `pointless`, `aimless`, `ctruncate`, `freerflag` | 2 h |
| `dials` | DIALS 3.14 or later (CCP4 9 has it) | 4 h |
| `xia2` | `xia2` 3.8 or later, with DIALS (CCP4 has both) | 4 h |
| `autoproc` | autoPROC's `process` 1.0.5 or later, or a dated snapshot, with its licence, and the XDS, plug-in and CCP4 it uses | 6 h |

**XDS's plug-in.** Where a master's images are one virtual dataset, as an NXmx master's often
are, use [Durin](https://github.com/DiamondLightSource/durin) v2026-08 or later: on an EIGER2's,
Durin 2023-10 could not read the images and Neggia 1.2.0 crashed. Name it in `RAPD3_XDS_PLUGIN`.

On a machine for comparison work, with those programs on the PATH and the images mounted:

```bash
rapd3 worker start NAME --takes rapd-integrate,dials,xia2,autoproc -j 16 \
    --hub https://HUB:8731 --ca ca.pem --join TOKEN --storage NAME=MOUNT
```

Name only the pipelines it is to take, one worker for each job to run at a time, and share
the cores between workers with `-j`. Nothing changes on the workers there are: they do not
take these unless told to.

- **`rapd-integrate`** is the method of RAPD 2's `integrate`, written anew. XDS indexes
  with all the images, then half, then a quarter if it must; integrates to the
  detector's edge; and again to where CC½ stops being significant, from the geometry it
  refined. POINTLESS finds the space group and AIMLESS merges without scaling again,
  cutting where CC½ falls to 0.3 or I/σ(I) to 1.5, whichever comes first. The geometry
  is read from the master file (`nxmx.py`).
- **`dials`** is the method of RAPD 2's DIALS pipeline, written anew: each program once,
  with its defaults, Friedel mates apart in scaling and a medium absorption correction,
  cut where CC½ falls to 0.3.
- **`xia2`** decides for itself, going back over steps, with DIALS by default; the setting `pipeline=3dii` uses
  XDS. Its limit is where CC½ falls to 0.3, as mxi's is here.
- **`autoproc`** gives autoPROC's ordinary result, with STARANISO's in the summary's
  `anisotropic` and its merged file among the others. Figures are read from autoPROC's
  XML and its tables. It knows a master only as DECTRIS's own file writer makes one, and takes
  every length for metres, so an NXmx master is written again in that form in the job's folder
  (`nxmx.as_dectris_writes`), its images linked, and the rotation axis is given apart.
- ISa is given on one scale: 1/√(a·b) for XDS's error model, 1/(a·b) for DIALS's and mxi's.

The tests run against stand-ins for all of these programs (`tests/data/fake_reductions.py`),
and read the display blocks from samples trimmed from real runs (`tests/data/printed`).
*Tried on real data (2026-12-30):* all four, on 1,800 images of thaumatin from an EIGER2 16M, on a
Linux machine of 32 threads. *Not yet tried:* `pipeline=3dii`.
