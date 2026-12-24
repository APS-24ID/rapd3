# remote reads the outlet's records and notices, not rapd3's events

*Decided by the maintainer on 2026-12-21. Amends ADR 0013: remote and necat-stats read the outlet's records, and remote follows the outlet's notices, not rapd3's `events` stream. Builds on ADR 0015's outlet. Amended 2026-12-22 by ADR 0019: remote reads one more kind of record, the dataset summary, and the stream carries those whole in place of notices. Where this record says notice, read dataset summary; the other three kinds are for nightly readers such as necat-stats, and are not announced.*

The outlet, a command in core rapd3 (`rapd3 outlet`) run as its own service beside the hub, follows rapd3's record by change stream and writes three kinds of outlet record for systems outside rapd3:

- **dataset**: its id, session, group and the beamline's identifiers from the signal (the detector's series id, beamline, master path, run number, puck, sample, position);
- **job**: one per job on a dataset, naming its pipeline, holding its progress (current step, how far, when it changed), updated in place while it runs, and then its outcome (done, negative with its message, failed or lost);
- **result summary**: one per finished result, with the figures a reader shows for that pipeline, naming its job and dataset.

*Added 2026-12-22:* every record carries `series_unique_id`, the unique id the detector gives each series, under the name the detector gives it in the master file, so that it has one name from the detector to remote. It is how remote identifies data. It is kept apart from `source_dataset_id`, the id rapd3 matches signals by, which for most collections is the beamline's own record id. It is null for a dataset added without a signal, or whose signal gave none.

Files, sessions, projects, samples, people and provenance stay in rapd3. Records carry ids only; rapd3 publishes stable page addresses, such as `/datasets/{id}`, and a reader builds links to rapd3's website from a base address it is configured with.

After each write, the outlet adds a **notice** to a Redis stream of its own: the record's sequence, kind, record version and id, its dataset, series id, session and group. A notice is sent only once its record exists, and at least once: each record gets a rising sequence number in the transaction that writes it, and after a restart the outlet announces every record past the last sequence it sent. remote reads the stream from the last sequence it handled, with a read-only user for that stream alone, and ignores a sequence it has seen. When a notice's sequence is not the next one, after a crash, a restart or a trimmed stream, remote reads the records past the last sequence it handled from its database. The stream is capped at about 100,000 notices.

The outlet always upserts on the record id, so writing a record twice does no harm. At NE-CAT, the outlet's records go into a database of their own on rapd3's replica set, so each record and the outlet's resume token are saved in one transaction. remote and necat-stats each read it with a read-only user.

The outlet writes from when it is switched on, with no backfill of what rapd3 did before. It keeps that time, and a rebuild replays rapd3's record from it. At NE-CAT it is switched on at M6 (ADR 0013).

Within a record version, fields may only be added. Any other change is a new version, which the outlet writes alongside the old one until readers have moved. The definitions are published in this repository as JSON Schema, one per kind and version, with the page addresses, and are tested against what the outlet writes.

The outlet sets a heartbeat in Redis with how far it is behind rapd3's newest change. The hub shows it on its status page and in `/api/v1/health`, and warns when it is silent, or more than five minutes behind while rapd3 has new changes. Processing does not wait for it.

## Considered Options

- **remote follows rapd3's `events` stream (ADR 0013).** Replaced. remote could see `job.finished` before the outlet had written the result, so every reader would handle that race. rapd3's events would be a public interface beside the outlet's records, two shapes to version. A slow reader would sit on the stream the hub and workers depend on, and remote's user would reach rapd3's keys. remote would also filter every event by group itself.
- **Finished results only, with live progress on rapd3's website.** Rejected: live progress reaches remote. Keeping progress as a record per job, updated in place, lets a client that opens late, or reconnects, read the current state, and keeps every notice meaning the same thing: this record now exists or has changed.
- **Progress carried in the notice alone.** Rejected for the same reasons: a client joining mid-job sees nothing until the next step, and notices would come in two kinds.
- **Notices sent once, best effort.** Rejected: a crash between the record's commit and its notice would lose the notice for good. Exactly once would need the record and notice committed together, which MongoDB and Redis cannot do without a two-phase scheme.
- **A consumer group for remote.** Not needed: remote fills any gap from its database by sequence, so reading from a remembered position is enough. A group can be added later without changing the stream.
- **remote's own MongoDB as the target.** Allowed by settings, since the outlet always upserts, but not at NE-CAT: on rapd3's replica set, a record and the resume token share a transaction, and there is no other server to run.
- **A backfill of everything rapd3 did before the outlet was switched on.** Rejected by the maintainer: remote shows rapd3's results from switch-on.
- **A second set of records for necat-stats, or rapd3's HTTP API.** Rejected: dataset, job and result summary hold what nightly statistics need, and a second set would double the versioning work.
- **Full addresses of rapd3's pages in each record.** Rejected: moving the hub would leave every record written wrong.
- **The outlet's shapes in a site package.** Rejected: nothing in the three kinds is NE-CAT's own. Another site gets them by running the same command with its own settings.

## Consequences

- ADR 0013's lines on remote and necat-stats are replaced: remote follows the outlet's notices and reads its records; necat-stats reads the same records. Other consumers may still read rapd3's `events` stream with their own group, but it is not a versioned interface.
- rapd3 ships `rapd3 outlet`, its service, its JSON Schemas and page addresses, and a reference reader for remote in `sites/necat/`. _Not yet written (2026-12-24)._
- An administrator makes the outlet a Redis user on every server, as for workers (ADR 0003), allowed only to add to its own stream and set its own heartbeat key, and a read-only user for remote on that stream. The outlet's MongoDB user reads rapd3's database and writes only the outlet's. _Amended 2026-12-23: the outlet's user may also read its own stream (`XRANGE`, `XREVRANGE`), to find summaries a replaced master dropped and send them again. Without that right it warns once and does not look._
- The status page, its mockup and the health read gain the outlet.
- rapd3's page addresses become a public interface, versioned like the records.
