# Outside systems read rapd3's published outputs

*Decided by the maintainer on 2026-12-05. Settles item 3 of section 8.2 in `docs/research/rapd3-phase1-plan.md`; recorded there as decision 25 and milestone M6. Amended 2026-12-21: remote follows the outlet's notices and reads its records, not rapd3's `events` stream, and necat-stats reads the same records (ADR 0016). Amended 2026-12-22: the outlet keeps one collection, the dataset summaries, in remote's database (ADR 0019).*

Systems outside rapd3 receive its results by reading what rapd3 publishes: the Redis `events` stream, through their own consumer group with a read-only user, for what is happening, and the shared record for what is done. rapd3 does not translate its results into RAPD 2's pub/sub channels, collections or document shapes, and it writes into no other system's database. A publisher in a site package that reshapes events stays in the design, but only for a system that cannot read a stream. Phase 1 has none.

At NE-CAT, in phase 1b (M6, after the trial beside RAPD 2):

- **remote** follows `job.step` and `job.finished` on the stream and sends each event only to the clients of its session. It reads `reduce/1` and `fit-ligand/1` results from the shared record for its cards, and shows them beside RAPD 2's, labelled by system.
- **necat-stats** reads the shared record nightly.
- **The copier**, built in M4 and switched off until M6, puts rapd3's files in users' directories.

A dataset keeps the beamline's identifiers from the signal: beamline, storage location, master file path, run number, puck, sample, position and any source ids. The shared record indexes session with master path, so remote matches a rapd3 result to the run it already shows. No RAPD 2 id enters rapd3.

Not receivers in phase 1: remote1_ui (unless NE-CAT confirms it is still deployed; its use that matters, pre-filling collection from a strategy, needs snapshots), the collection software, which reads nothing from RAPD today, and notifications to people. A later notifier can read the stream like any other consumer.

## Why

A search of NE-CAT's repositories on 2026-12-05 found that every outside reader of RAPD 2 reads index or integration results. Phase 1 makes neither in RAPD 2's form; it makes mxi reductions and DIMPLE fits. Writing them in RAPD 2's shapes would mean a second writer in RAPD 2's database, which ADR 0001 rules out. RAPD 2's shapes have no place for provenance, record hashes or file roles. And every reader would have to change again when RAPD 2 is retired. Reading rapd3's published, versioned shapes is one change that lasts. Streams also let a reader catch up after a disconnect, which pub/sub does not.

## Considered Options

- **A publisher writing RAPD 2's channels and collections**, so readers need no change. The plan's earlier wording. Rejected for the reasons above.
- **No outside broadcast in phase 1**, leaving RAPD 2 to serve every reader. Rejected by the maintainer: broadcasting results is a phase 1 goal, and phase 1b after the trial satisfies it without showing users unchecked results.
- **Broadcasting from the start of the trial.** Rejected. M5 is where rapd3's results are first checked against RAPD 2's; users see them only once that comparison is good.

## Consequences

- remote and necat-stats change to read rapd3. That is their own work, not counted in rapd3's effort. rapd3 gives them a consumer guide, read-only users and a reference consumer in `sites/necat/`.
- The events, the summary models and the shared record's shapes are a public interface. Changing one is a new version, as ADR 0001 already requires.
- During the overlap a dataset can have a RAPD 2 result and a rapd3 result. They meet only in remote, which labels each.
- remote's present live path sends RAPD 2's results to every client, not only the session's. rapd3's events carry the group so remote can filter, and remote must.
