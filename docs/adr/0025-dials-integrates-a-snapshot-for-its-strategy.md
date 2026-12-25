# DIALS integrates a snapshot for its strategy, in the job that finds its lattice

*Decided by the maintainer on 2026-12-24, after DIALS was tried by hand on three real snapshot pairs. Completes [ADR 0018](0018-a-snapshot-is-characterised-at-the-angles-the-collection-used.md), which left the strategy until mxi could integrate a wedge of one image.*

`mxi-characterise` still finds the spots and the lattice with mxi. When there is a lattice, it then has DIALS index and integrate the images and rapd3-strategy plan a collection from them. A snapshot still has one result: the strategy is an added optional part of `characterise/1`.

- **The lattice never waits on the strategy, or fails with it.** The lattice is shown as soon as it is found. If either program is missing, stops or hangs (each step has five minutes), the job still succeeds, and `strategy_missing` says why there is no plan. mxi stays the one program the pipeline requires.
- **DIALS searches for the orientation of the cell mxi found.** It indexes the wedges together. If that does not index three quarters of each wedge's spots, it tries each wedge alone. A cell other than mxi's is refused.
- **The plan's symmetry is a cautious one.** The lattice is the highest DIALS recommends, and rapd3-strategy plans for the lowest symmetry it could have. From one image it plans in P1, for a full turn.
- **The site gives its beam centre and its limits.** Both are settings of the job, which a site gives through `rapd3 start --rule-options FILE`. Limits it does not give are rapd3-strategy's guesses, and it can mark one it does give as a guess of its own (`guessed`). The summary lists both (`assumed_limits`) and the page says the plan is not one to collect by.
- **A snapshot of one image goes through too.** mxi's import refuses it, having no rotation to read. DIALS's import, told the rotation, writes the same experiment list, and mxi goes on from it.

## Why

DIALS integrated all three pairs. Their orientations agreed to 0.4° with a full run from the same crystal, and most of their profile-fitted intensities correlated with it at 0.7 to 0.9 as far as 2.5 Å.

How DIALS is asked matters more than anything else. The image files' beam centre was 0.6 mm off, about 8 pixels. With the centre corrected, and moved by up to 0.1 mm either way, there were 15 trials on the three pairs. Finding the cell for itself, DIALS indexed 7 of them. Given mxi's cell and searching for its orientation, it indexed all 15. With the files' own centre, the search indexed three quarters of both images for one pair in three.

## Considered Options

- **A second job on the same snapshot.** Rejected for ADR 0018's reason: two results for one snapshot.
- **Characterise with DIALS alone.** Rejected: mxi gives the lattice in seconds and found the right cell every time, and DIALS needs that cell.
- **Collect snapshots as finely sliced images, which mxi can integrate.** Not needed. It would change how the beamline works.
- **Wait for mxi.** Rejected: there is no date. If mxi comes to integrate one-image wedges, it can take DIALS's place here with nothing else changed.

## Consequences

- A snapshot's job takes about 40 seconds instead of about 6, and holds its worker for that time.
- A worker needs DIALS (CCP4 has it) and `rapd3-strategy` on its PATH to plan. One without them works as before.
- There is no dose until the collection sends a flux.
- remote is not sent the strategy yet: its record still has `strategy: null`.
- The strategies are not proven. They have been tried on one crystal of one protein, and not yet compared with BEST's.
