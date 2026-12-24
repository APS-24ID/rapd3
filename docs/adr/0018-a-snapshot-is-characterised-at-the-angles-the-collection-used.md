# A snapshot is characterised at the angles the collection used, one wedge at a time

*Decided by the maintainer on 2026-12-21, after four snapshot pairs collected that day were read by hand: their master files, the collection software's entries, and mxi on each.*

A **snapshot** is recorded as a **dataset** of kind `snapshot` (decided 2026-12-17). Its standard job is now `mxi-characterise`, answering the `characterise` question:

- **One pipeline, proposed by its own planner rule.** `characterise-when-complete` proposes `mxi-characterise` on each snapshot a sender makes complete, as `reduce-when-complete` does `mxi-reduce` on each run. The strategy joins the same pipeline later, once mxi can integrate one-image wedges. A user gets one result per snapshot.
- **The angles come from the collection, not the master file.** The sender sends each **wedge** (`start`, `width`, `images`, in the file's order) in the signal, worked out from the collection software's start, width, pair offset and frame count. The hub keeps them in the dataset's meta, with the exposure and transmission. The rule copies them into the job's settings, so the job records the angles it used and can be run again by hand. Without them, the pipeline reads the master's angles, takes a two-image master as a pair 90° apart, and says so in the result (`angles_from: master`).
- **Each wedge is indexed on its own; the lattice is the best wedge's.** Each wedge gets its own spots and index. When mxi's guess of the longest cell edge indexes too few spots, the wedge is indexed again with larger limits. The lattice comes from the wedge that indexes the most spots, and counts only if it indexes at least half of that wedge's spots.
- **The summary is `characterise/1`:** each image's angle, spots and spots indexed; the lattice, meaning the P1 cell, the highest-symmetry Bravais lattice it fits, every other lattice it fits with its distortion, and the fraction indexed; a resolution estimate from the spots; the mosaicity (empty for now); and `angles_from`. There is no space group, which needs intensities. The strategy will be an added optional field, which keeps the version.
- **A run links to its snapshots through the sample, when read.** A run's page lists the snapshots of the same `sample_id` taken before it. A snapshot's page lists the runs after it. Nothing is stored. A `planned_by` link waits until rapd3 gives strategies and the collection software says which plan a run used.

## Why

All four pairs collected on 21 Dec are one detector series of two images. The master file writes their angles as start and start + 1°, which is wrong for a pair taken 90° apart. Its start also disagreed with the requested start for two of the four (requested 290°, written 90°; requested 90°, written 0°). On the master's angles, mxi indexed 30% of one pair's spots, to a cell that does not exist. Indexing each image alone and comparing the two orientations gave about 91° between them about the spindle. That matches the collection's 90° offset, not the master's 1°.

Indexing a pair's two wedges together was unreliable even at the right angles: 23–75% of spots indexed, depending on the options, with or without the known cell. Each wedge on its own did better. A first image indexed 99–100% to thaumatin's cell, and the second images did once mxi was allowed a longer cell edge (its guess from the spot spacing was 79–90 Å against a 150 Å edge). With that retry, three pairs gave tP, 57.7 57.7 149.8 Å, from 99% of their best wedge's spots. The fourth pair, at 0.2% transmission, had no spots, which is a correct negative.

mxi 1.3.6 cannot integrate a one-image wedge yet: it predicts no reflections. rapd3-strategy's `plan` needs integrated reflections, so a strategy has to wait for that. (*It did not have to: since 2026-12-24 DIALS integrates them, in the same job; see [ADR 0025](0025-dials-integrates-a-snapshot-for-its-strategy.md).*)

## Considered Options

- **An index job, then a strategy job on its result.** Rejected for now: two results per snapshot, and the strategy needs the same files the index wrote. One pipeline can add the step.
- **Trusting the master's angles, taking every two-image master as a pair 90° apart.** Kept only as the fallback. It breaks silently if the offset changes, and it keeps a start that was wrong on the day. A strategy's start angle has to match the goniometer.
- **Indexing the wedges together.** Rejected on the day's data. Revisit when mxi's joint indexing of thin wedges improves, because two wedges 90° apart constrain the cell better than one.
- **A stored link from a run to its snapshot.** Rejected until it can be known rather than guessed.

## Consequences

- The sender sends `wedges`, `exposure` and `transmission` for every collection whose entries give a start and width, runs included. The hub refuses a signal whose `wedges` are malformed. Until the live sender runs this code, snapshots are characterised on the master's angles and say so.
- The lattice classifier is rapd3's own (gemmi's metric symmetry and Niggli reduction), tested against known lattices. It reports alternatives, not a choice among them.
- Asked of mxi: integration of one-image wedges, a 1° width kept for a one-image sweep on import, and more reliable joint indexing of two thin wedges.
