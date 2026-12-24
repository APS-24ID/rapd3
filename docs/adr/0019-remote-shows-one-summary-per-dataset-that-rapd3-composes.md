# remote shows one summary per dataset, which rapd3 composes

*Decided by the maintainer on 2026-12-22. Amends ADR 0016: the outlet's stream carries dataset summaries, not notices, and they may be kept in their reader's database; and ADR 0013, which had rapd3 write into no other system's database.*

remote shows a card for each collection, with one line on it for rapd3: the space group, resolution and a few figures of a run, or the lattice of a snapshot. It shows no more of a result than that line. The outlet writes it as a fourth kind of record, the **dataset summary**, one per dataset, in a collection of its own (`rapd3_summaries`), and sends it whole on the stream each time it changes. remote reads that collection and that stream, and nothing else.

At NE-CAT that collection is in remote's own database, on the replica set that holds rapd3's (`--summaries-database`). remote reads it over the connection it has, and its backups cover it. The outlet's user may write that one collection there and nothing else, and stays its only writer. The write is still in one transaction with the outlet's state, which stays in the outlet's database with the other records.

- **What it shows.** The newest successful reduction of a run, or characterisation of a snapshot. A later job that is queued, running, or gives no result does not hide it. With no success yet, the summary is the newest job: its state, its last finished step, or why it gave no result. With no job, it is the state of the dataset.
- **A ligand fit** made from the reduction shown adds its R-work and R-free. It does not replace the reduction, and goes when a newer reduction does.
- **More results.** The summary counts the results that answer the same question, the one shown and negative ones included, and says whether another job is under way.
- **Figures** are rounded for display. The result summary holds them all.
- **Matching.** remote matches a summary to its card by `series_unique_id`, the detector's unique id for the series.
- **Who may see it.** remote decides, from its own card: it asks only for the series on cards the user can see, sends a live summary only to that card's session, and shows a summary that matches no card to nobody. It does this on its server, since its read-only user can read every group's summaries. The summary has a session and group for when the signal gives them.
- **Kept for good.** A summary is about 1 kB. Collections from before the outlet was switched on have none, unless they are processed again.

Summaries have a sequence of their own, which rises by one with each summary written. A reader ignores a sequence no higher than that of the summary it holds, and on a gap reads the summaries past the last one it handled. The outlet writes what is true when it looks, so changes very close together make one summary. _Amended 2026-12-24: when the Redis master changes, or a connection to it was lost, the outlet looks for the last 2,000 summaries it sent, and again 15 s later, and sends again those that are gone and have no newer one. A summary may therefore arrive after later ones; the sequence rule covers it._

The dataset, job and result summary records of ADR 0016 stay, for readers such as necat-stats that read them nightly. They are not announced on the stream. A kind of message can be added when a reader needs it.

## Considered Options

- **remote composes its line from the three records.** Rejected: remote would hold rapd3's rule for which result counts, and need three queries for each page. Following the notices alone, it would let a failed reprocess hide a good result.
- **The newest job, whatever its outcome.** Rejected for the same reason.
- **Always the standard job's result.** Rejected: people reprocess because the first result was not right.
- **remote shows the whole result, or its main table.** Rejected by the maintainer: remote shows the line, and rapd3's page the rest.
- **Summaries and notices on one stream.** Rejected: remote would ignore most of what it reads, and nothing else reads the stream.
- **rapd3 looks up each dataset's session in the beamline's records.** Rejected: another system to depend on, and two places that could disagree on who may see what.

- **The summaries in the outlet's own database**, as ADR 0016 had it. Not at NE-CAT: remote would need one more connection and user to read one collection. It is the default elsewhere.
- **"Strip" as the name**, the first one used. Rejected: it says how the line looks on one page, where another plot already has that name.

## Consequences

- The stream holds results, not only ids. Outside rapd3, only remote's user may read it.
- The summary's shape is a public interface, versioned like the other records, and a proposal until remote's developers agree to it.
- rapd3 decides what remote's line says. Changing the rule changes every reader at once, and summaries can be written again from rapd3's record.
