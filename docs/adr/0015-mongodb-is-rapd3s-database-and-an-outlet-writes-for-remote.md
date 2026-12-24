# MongoDB is rapd3's database, and an outlet writes the records NE-CAT's remote system reads

_Decided 2026-12-20. Replaces ADR 0001's private working store and its shared record written by the hub (decision 42 in the phase 1 plan)._

_Amended 2026-12-21 and 22 (ADRs 0016, 0019): the outlet is part of the core (`rapd3 outlet`), writes to a database of its own, and keeps one collection, the dataset summaries, in remote's. SQLite stays for the message layer on a single machine._

rapd3 keeps everything in MongoDB, on a single machine as at NE-CAT: the queue, jobs and their attempts, the event log, datasets, results, the ledger, projects and samples, users and memberships, and pool settings. SQLite, SQLAlchemy and Alembic go. A single machine and CI run a local `mongod` as a one-node replica set, so multi-document transactions and change streams work everywhere. At NE-CAT, rapd3's database runs on a replica set. Heartbeats and messages stay in Redis (ADR 0003).

Each change is still written with its event in one transaction, now a MongoDB transaction. Documents in rapd3's database carry a shape version, and the hub moves old documents forward when it opens the database, as Alembic's migrations did. These shapes are rapd3's own, and no other system reads them.

A separate process, the outlet, writes the records NE-CAT's remote system reads. It follows rapd3's database by change stream, keeping its resume token, and writes versioned records, in shapes agreed with remote, into the database remote reads. It is that database's only writer. The outlet being down or behind delays remote but not processing. Its records can be rebuilt by replaying rapd3's database.

## Considered Options

- **A private SQLite store with a shared MongoDB record written by the hub (ADR 0001).** Replaced. It meant two databases that hold the same records, a retry queue between them, and a rebuild of the working store from the shared record (decision 32). With MongoDB as the one store, the permanent copy is rapd3's own database.
- **MongoDB at NE-CAT and SQLite on a single machine.** Rejected: every change to the hub would be built and tested on two stores.
- **Remote reading rapd3's database directly.** Rejected for ADR 0001's reason: shapes that another system reads and rapd3 cannot change without breaking it. The outlet keeps one writer, and keeps the shapes remote reads separate from rapd3's own.

## Consequences

- rapd3 needs a MongoDB server on every machine that runs a hub. The plan's earlier rule that the core installs and runs on one machine with no database server is dropped. A worker needs no MongoDB.
- rapd3's MongoDB database is what is backed up and kept for good.
- The record shapes remote reads, their versions and their published definitions (ADR 0001's rules for a shared record) now apply to the outlet's records.
- Ids are unchanged: MongoDB object ids, the same in rapd3, events, the outlet's records and remote (ADR 0001, as amended 2026-11-29).
- RAPD 2's database is still never written (ADR 0001).
