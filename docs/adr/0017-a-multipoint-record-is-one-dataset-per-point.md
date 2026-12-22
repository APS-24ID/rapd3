# A multipoint record is one dataset per point, ended by the next point's arming

*Decided by the maintainer on 2026-12-21, after looking at five multipoint collections in the sender's log and their files. Amended 2026-12-22 by ADR 0020: a point is complete when its files are announced, under the name given then; its files are looked for only if they are not.*

Some collection software can collect several points on one crystal under one request. Each point is a full rotation sweep of its own, with the request's frame count and the same start and range, written by the detector as its own series with its own master file. rapd3 treats each point as its own **dataset** of kind `run`:

- **Each point is a dataset, known by the detector's series id.** The sender sends the signal with `source_ids` set to `{<system>: <series id>}` (by default `detector`), so the hub never confuses two points. `sender_ref` stays the record's id, so all of a record's points can be found together, and `point` (from 0) says which one it is. The record's single `anticipated` signal has no `source_ids`. The first point fulfils it through `sender_ref`.
- **A point ends when the next point is armed.** The collection software sends one final status for the whole record. So the entry that names a new series gives the previous series' `complete`, and the record's final status (success, error, abort) ends only the last point. An error on point 3 leaves points 1 and 2 complete.
- **Each point's master file is the collection software's to name.** When the entries carry it, the sender uses it. Until then, the sender searches the record's directory (`[series] search`, a glob made from the record's values) and opens each match for the series id the detector writes into it. The file appears seconds after the point ends, so the closing signal is held for up to `search_for_s`. The entry is logged with what it waits for and acknowledged, and the signal is logged under the same entry id once sent or given up. A restart reads still-held signals back from the log. A point found by search sends no `started`, because its file has no name until it is written.
- **Merging points is later work.** It would be a job on a **dataset group** made of a record's points, not one dataset holding several sweeps.

## Why

All five logged multipoint collections (two points each) wrote one master per point holding the full sweep (900 frames over 90°–270° at each point on 21 Dec). The points are repeat sweeps at different places on the crystal, not wedges of one sweep. Each can be reduced alone, as a run is. A dataset per point therefore needs no new pipeline. One dataset per record would need datasets that hold several files, and a pipeline that merges them before anything could be reduced.

The master's name can't be worked out from the entries. Its number is the collection software's run counter for the file prefix, not the point's index: a second multipoint record in the same directory wrote points 3 and 4. A template like the one used for single runs therefore can't name it. The detector's series id is in both the entries and the master, so a search by it finds the right file whatever the name is.

## Considered Options

- **One dataset per record, with the points as wedges.** Rejected: the points are not wedges, and the hub, the website and every pipeline would need multi-file datasets first.
- **Leaving these collections out until the collection software names each master.** This was the position recorded on 2026-12-17. It is replaced by the search, so multipoint data reach rapd3 now. The search is dropped once the name is sent.
- **Ending every point at the record's final status.** Rejected: an abort on a later point would mark earlier, finished points aborted, or a failed point complete.

## Consequences

- The sender reads HDF5 when searching, only for files that match the search, and remembers each file's series id by path and modification time.
- Until the collection software sends a per-point end, a point's end is inferred. A point that was armed but never ran, followed by another point, would be sent as complete with whatever file the search finds, or given up if there is none.
- Asked of the collection software: the master file's name on each point's armed or running entry, an end status for each point, the number of points on the request, and each point's position on the crystal. With the name sent, `started` is sent for each point, and the search is not used.
