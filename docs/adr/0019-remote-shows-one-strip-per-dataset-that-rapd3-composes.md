# remote shows one strip per dataset, which rapd3 composes

*Decided by the maintainer on 2026-12-22. Amends ADR 0016: the outlet's stream carries strips, not notices.*

remote shows a card for each collection, with one line on it for rapd3: the space group, resolution and a few figures of a run, or the lattice of a snapshot. It shows no more of a result than that line. The outlet writes it as a fourth kind of record, the **strip**, one per dataset, in a collection of its own (`strips`), and sends it whole on the stream each time it changes. remote reads that collection and that stream, and nothing else.

- **What it shows.** The newest successful reduction of a run, or characterisation of a snapshot. A later job that is queued, running, or gives no result does not hide it. With no success yet, the strip is the newest job: its state, its last finished step, or why it gave no result. With no job, it is the state of the dataset.
- **A ligand fit** made from the reduction shown adds its R-work and R-free. It does not replace the reduction, and goes when a newer reduction does.
- **More results.** The strip counts the results that answer the same question, the one shown and negative ones included, and says whether another job is under way.
- **Figures** are rounded for display. The result summary holds them all.
- **Matching.** remote matches a strip to its card by `series_unique_id`, the detector's unique id for the series.
- **Who may see it.** remote decides, from its own card: it asks only for the series on cards the user can see, sends a live strip only to that card's session, and shows a strip that matches no card to nobody. It does this on its server, since its read-only user can read every group's strips. The strip has a session and group for when the signal gives them.
- **Kept for good.** A strip is about 1 kB. Collections from before the outlet was switched on have none, unless they are processed again.

Strips have a sequence of their own, which rises by one with each strip written. A reader ignores a sequence no higher than that of the strip it holds, and on a gap reads the strips past the last one it handled. The outlet writes what is true when it looks, so changes very close together make one strip.

The dataset, job and result summary records of ADR 0016 stay, for readers such as necat-stats that read them nightly. They are not announced on the stream. A kind of message can be added when a reader needs it.

## Considered Options

- **remote composes its line from the three records.** Rejected: remote would hold rapd3's rule for which result counts, and need three queries for each page. Following the notices alone, it would let a failed reprocess hide a good result.
- **The newest job, whatever its outcome.** Rejected for the same reason.
- **Always the standard job's result.** Rejected: people reprocess because the first result was not right.
- **remote shows the whole result, or its main table.** Rejected by the maintainer: remote shows the line, and rapd3's page the rest.
- **Strips and notices on one stream.** Rejected: remote would ignore most of what it reads, and nothing else reads the stream.
- **rapd3 looks up each dataset's session in the beamline's records.** Rejected: another system to depend on, and two places that could disagree on who may see what.

## Consequences

- The stream holds results, not only ids. Outside rapd3, only remote's user may read it.
- The strip's shape is a public interface, versioned like the other records, and a proposal until remote's developers agree to it.
- rapd3 decides what remote's line says. Changing the rule changes every reader at once, and strips can be written again from rapd3's record.
