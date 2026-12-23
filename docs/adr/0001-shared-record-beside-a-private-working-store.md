# A shared record that others read, beside the hub's private working store

_Superseded in part on 2026-12-20 by ADR 0015: MongoDB is rapd3's only database, and an outlet process writes the records NE-CAT's remote system reads. The rules here for records others read (one writer, versioned and published shapes, shared object ids, RAPD 2's database never written) still apply, now to the outlet's records._

The hub keeps its own private working store for work in progress: the queue, job leases and worker check-ins. No other system reads it. Beside it, rapd3 writes a shared record: the permanent record of sessions, datasets, dataset groups, results, projects and samples. Other systems, such as NE-CAT's remote system, read the shared record to display rapd3's results, and only rapd3 writes to it. A private store alone gives too little permanence and too little interoperability. Letting other systems write would bring back RAPD 2's problem: record shapes that every part depends on and nobody owns.

_Amended 2026-12-23 (ADR 0021):_ a record whose home is another system is changed there. rapd3 asks for the change and keeps the answer as its copy.

Every shared record carries its kind and a record version, a number naming the shape it is written in. A change that only adds fields keeps the version, and any other change raises it. While a shape is changing, rapd3 can write a record in both the old and the new version, so each system that reads it moves over when it is ready. Readers ignore fields they do not know. The shapes are published, one definition per kind and version.

Every record has a record id in MongoDB's object-id form. It is the same id in the working store, the shared record, events, and any outside system that keeps it, such as the Authenticator's lists of result ids. A record rapd3 creates gets a new id. A record that comes from a feed whose ids are already object ids, such as NE-CAT's Authenticator, keeps the feed's id as its record id, and notes which feed it came from. A feed whose ids are in another form gets new ids, and its own id is kept beside each one.

_Amended 2026-11-29:_ fed records reuse the feed's object id instead of being given a new one. NE-CAT's beamline already sends the Authenticator's session, sample and puck ids with every run, and remote already uses them, so a new id would have to be translated at every boundary. Object ids do not collide, so ids from the feed and ids rapd3 makes can share one space.

At NE-CAT the shared record is a new MongoDB database, not RAPD 2's, so rapd3 never writes to the database RAPD 2 depends on while both run.

_Amended 2026-12-02:_ RAPD 2's results are not copied in; the record holds only results rapd3 made, each with full provenance and in the ledger (ADR 0007). RAPD 2's database is kept read-only when RAPD 2 is retired, with a small viewer for old results, and outside systems look an id up in both. The original wording copied RAPD 2's results in unchanged, marked as RAPD 2's shape. A separate package, `rapd3-mongo`, does the writing, so the core package installs without a MongoDB client, and a personal installation has no shared record unless it asks for one.

## Considered Options

- **The hub's store as the only database, with events as the only output.** Rejected. Results would exist only inside one service's private file. Other systems could not keep or query them, and the record would last only as long as that file.
- **One database that rapd3 and other systems all read and write.** Rejected. This is how RAPD 2 works, and it is why RAPD 2's document shapes cannot change without breaking someone.
- **Writing rapd3's records into RAPD 2's MongoDB database.** Rejected. During the overlap, a fault in rapd3 could damage the record RAPD 2 and its users depend on.
- **One version for the whole record set instead of a version per record.** Rejected. Every reader would have to move whenever any one kind of record changed shape.
- **New ids for fed records, with the feed's id kept beside them.** The original wording of this record; replaced on 2026-11-29. Every run from the beamline and every link remote holds would need translating, for no gain while the feed's ids are already object ids.
- **The shared record as the hub's only store.** Rejected. Leases and check-ins change many times a second, need transactions, and mean nothing outside the hub. Keeping them private also keeps the core free of a database server.

## Consequences

- Each shared record has one writer. A reader that needs something changed asks rapd3 through its interface and never edits a record.
- The shared record is the copy that is backed up and kept for good. The working store can drop finished work once it has been written out.
- _Amended 2026-11-30:_ users, groups and memberships are written to the shared record too, so that it is the only thing to back up and the working store can be rebuilt from it. Outside readers' role leaves out the users and memberships collections unless a site grants them.
- Writes to the shared record are queued in the working store and retried. An outage of the shared database delays the record but does not stop processing.
- Changing a record's shape now has a cost: a new version, its published definition, and a period of writing both versions. That cost is the price of readers not breaking.
- RAPD 2's old results are read from RAPD 2's own database, read-only after RAPD 2 is retired (amended 2026-12-02; before, they were to be copied in).
