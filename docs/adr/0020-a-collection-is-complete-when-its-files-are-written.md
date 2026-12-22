# A collection is complete when its files are written

*Decided by the maintainer on 2026-12-22. Amends ADR 0017: a point's file is named by the beamline, and its end no longer rests on the next point.*

The beamline's `success` says that a scan has finished. The detector's files are written some seconds later, under a name the sender had to make from a template or, for a multipoint record, look for by opening files. The beamline now writes one more entry for each series: its files are written, with the master file's path; they are late; or they failed, with a reason.

- **The sender holds `complete` for that entry**, matched by the series id, and sends it with the path the entry gives.
- **Late, or never heard of within three minutes:** it sends what it would have sent before, with the name made or looked for. A worker waits a while for a file that is not there yet. So a missing entry delays processing and does not lose it.
- **Failed:** the collection is `aborted`, with the reason.
- **An entry on files says nothing of its record's state.** It may come after the record's next point is armed, so it neither ends that point nor changes what the sender remembers of the record.
- **The hub takes the file named at the end** in place of the one named when collection started, unless another dataset holds it.

The statuses' names are set in the site file (`[files]`). Without them the sender works as before.

## Considered Options

- **Map the "files written" status to `complete` and drop `success`.** Rejected: that entry carries little of the record, and comes after a multipoint record has moved on. A collection whose entry never came would never be processed.
- **Keep sending `complete` at the scan's end, and leave the waiting to the workers.** Rejected: the name is still a guess, and a point's file still has to be looked for.
