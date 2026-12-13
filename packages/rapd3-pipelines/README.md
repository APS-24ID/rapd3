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
