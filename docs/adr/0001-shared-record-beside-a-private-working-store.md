# A shared record that others read, beside the hub's private working store

The hub keeps its own private working store for work in progress: the queue, job leases and worker check-ins. No other system reads it. Beside it, RAPD 3 writes a shared record: the permanent record of sessions, datasets, dataset groups, results, projects and samples. Other systems, such as NE-CAT's remote system, read the shared record to display RAPD 3's results, and only RAPD 3 writes to it. A private store alone gives too little permanence and too little interoperability. Letting other systems write would bring back RAPD 2's problem: record shapes that every part depends on and nobody owns.

Every shared record carries its kind and a record version, a number naming the shape it is written in. A change that only adds fields keeps the version, and any other change raises it. While a shape is changing, RAPD 3 can write a record in both the old and the new version, so each system that reads it moves over when it is ready. Readers ignore fields they do not know. The shapes are published, one definition per kind and version.

Every record has a record id that RAPD 3 assigns in MongoDB's object-id form. It is the same id in the working store, the shared record, events, and any outside system that keeps it, such as the Authenticator's lists of result ids. A record that came from a feed also keeps the feed's own id.

At NE-CAT the shared record is a new MongoDB database, not RAPD 2's. RAPD 2's results are copied into it unchanged and marked as RAPD 2's shape, so RAPD 3 never writes to the database RAPD 2 depends on while both run. A separate package, `rapd3-mongo`, does the writing, so the core package installs without a MongoDB client, and a personal installation has no shared record unless it asks for one.

## Considered Options

- **The hub's store as the only database, with events as the only output.** Rejected. Results would exist only inside one service's private file. Other systems could not keep or query them, and the record would last only as long as that file.
- **One database that RAPD 3 and other systems all read and write.** Rejected. This is how RAPD 2 works, and it is why RAPD 2's document shapes cannot change without breaking someone.
- **Writing RAPD 3's records into RAPD 2's MongoDB database.** Rejected. During the overlap, a fault in RAPD 3 could damage the record RAPD 2 and its users depend on.
- **One version for the whole record set instead of a version per record.** Rejected. Every reader would have to move whenever any one kind of record changed shape.
- **The shared record as the hub's only store.** Rejected. Leases and check-ins change many times a second, need transactions, and mean nothing outside the hub. Keeping them private also keeps the core free of a database server.

## Consequences

- Each shared record has one writer. A reader that needs something changed asks RAPD 3 through its interface and never edits a record.
- The shared record is the copy that is backed up and kept for good. The working store can drop finished work once it has been written out.
- Writes to the shared record are queued in the working store and retried. An outage of the shared database delays the record but does not stop processing.
- Changing a record's shape now has a cost: a new version, its published definition, and a period of writing both versions. That cost is the price of readers not breaking.
- Copying RAPD 2's results into the new database is one more step before RAPD 2 is retired. Until it is done, RAPD 2's old results are read from RAPD 2's own database.
