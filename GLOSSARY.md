# rapd3

rapd3 processes macromolecular crystallography data when it is told the data are ready, and tells people and other systems what it found. It is a rebuild of RAPD as a set of smaller packages.

## Language

### Processing code

**Wrapper**:
The code that knows one crystallography program: how to run it, read what it writes, ask its version and recognise its failures. The only code that starts a program.
_Avoid_: Plugin, tool, adapter, driver

**Pipeline**:
The code that answers one question by calling wrappers in order and choosing between steps. It never starts a program itself.
_Avoid_: Tool, workflow, task, recipe

**Question**:
One of the fixed things a pipeline can answer, such as `characterise`, `reduce`, `assess` or `fit-ligand`. Pipelines that answer the same question return results in the same shape.
_Avoid_: Job type, pipeline type, kind

**Planner rule**:
A small piece of code that is told what happened, such as a job ending, and proposes the jobs that should follow. The hub decides whether and when they run.
_Avoid_: Trigger, recipe, workflow step

**Standard pipeline**:
The one pipeline a site chooses to answer a question for the collection software. Its result is the one sent as the answer.
_Avoid_: Default pipeline, main pipeline

**Result**:
What a finished job produced: its summary, display blocks, files and provenance. Kept as it was made, never rewritten.
_Avoid_: Output, report

**Summary**:
The part of a result that every consumer reads, in the shape defined for its question and at a stated version of that shape. Two pipelines that answer the same question give summaries that can be compared field by field.
_Avoid_: Result (for this part alone), statistics, header

**Display block**:
A part of a result made only to be shown, such as a table or a plot. What other programs need is in the summary.

**File role**:
What a file in a result is for, from a fixed list for its question, such as the merged data or the log. Consumers ask for a file by its role, never by its name.
_Avoid_: File type, output name

**Hand-over format**:
The one format rapd3 uses for a file role, such as MTZ for merged data. A program's own format is converted to it only when the file fills a role; the original is kept for a time on the results location.
_Avoid_: Native format, canonical format, standard format

**Provenance**:
The account of how a result was made: who asked and with which settings, what ran where, the inputs it used and the results it was built on. A result without it is not accepted.
_Avoid_: Metadata, history

**Record hash**:
The checksum of a result's content together with the record hashes of the results it was built on. Changing any earlier result changes every record hash that depends on it.
_Avoid_: Checksum (that is for a single file), fingerprint

**Input hash**:
The checksum of what a job was asked to do: its pipeline, settings, inputs and program versions, but not where, when or for whom it ran. Two jobs with the same input hash were asked the same thing, though their results may differ slightly.
_Avoid_: Cache key, job hash

**Ledger**:
The append-only list of every accepted result's record hash, each entry linked to the one before it, so that a result removed, reordered or added later shows.
_Avoid_: Blockchain, audit log

**Reference free set**:
The free-R flags a project's model was refined against, kept with the project so that later refinements against new data test the model on the same reflections.
_Avoid_: Test set, free flags file

**Supersede**:
What a newer result does to an older, wrong one it corrects. Both stay, and the older is never edited, but readers leave it out. Running a job again does not by itself supersede its earlier result.
_Avoid_: Replace, overwrite, update

**Share link**:
A link that opens one result, and nothing else, for someone with no account, until it expires or is ended. It lets them view the result, or view it and download the processed data.
_Avoid_: Public link, guest access, shared result (the shared record is another thing)

### Running work

**Hub**:
The one service that holds rapd3's records and its queue of jobs, and decides what runs.
_Avoid_: Server, controller, control, backend

**Worker**:
The program on a compute machine that takes jobs from the hub one at a time and runs them. It is started with the pipelines it takes, so two pipelines that answer the same question can be kept on different machines. A machine may run several workers, each taking its own share of the machine.
_Avoid_: Launcher, node, agent, runner

**Pool**:
The workers a hub has admitted, and the machines they run on. Staff add a worker, which then joins with a one-time token, and remove it, which revokes its credentials. With no Redis, the pool is the workers on the hub's own machine: the one `rapd3 start` runs, and any others started there.
_Avoid_: Cluster, farm

**Rank**:
A worker's place in the order of preference among the workers that take the same pipeline. A job goes to the best-ranked worker that is free, and an urgent job may wait briefly for one.
_Avoid_: Tier, weight

**Benchmark**:
A machine's measured time for the processing chain on one dataset, from `rapd3 worker benchmark`, with what the machine had when measured. People compare machines by it. The hub does not use it yet: among workers of equal rank, the one idle longest is given the job.
_Avoid_: Speed test, score, rating

**Job**:
A request to run one pipeline on one dataset or dataset group, with its settings and its outcome.
_Avoid_: Task, process, submission

**Attempt**:
One try at running a job, numbered from 1. A job whose worker is lost is queued again as a new attempt.

**Priority**:
How soon a job should run: a number, higher first, and the older job first among equals. It is 0 unless whoever queues the job gives another.
_Avoid_: Urgency, importance

**Hold**:
Keeping an important job back for a short time for a busy worker of the best rank, rather than giving it to a worse-ranked one at once.

**Negative**:
The outcome of a job that ran to the end and whose answer is no, such as "could not index". Not a failure.
_Avoid_: Failed, error

**Lost**:
The outcome of a job whose worker stopped reporting before it finished.
_Avoid_: Hung, stuck, timed out

**Heartbeat**:
A key a process renews in the message layer to say that it is running. A worker's also names the job it holds.

### Signals and consumers

**Signal**:
The message by which a sender tells the hub about a dataset: that it is coming, being collected, complete and ready to process, stopped early, or not coming after all. The hub waits for it and never looks for data itself.
_Avoid_: Announcement, trigger, watch

**Anticipation**:
A dataset a sender says is coming, before any frame. It is not a dataset yet, and lapses if collection does not start.

**Sender**:
A program outside rapd3's core that sends signals, such as the one at a beamline. `rapd3 process` sends none: it adds the dataset and queues its job itself.
_Avoid_: Watcher, monitor

**Message**:
Anything one rapd3 process sends another through the message layer: a signal, a job, a worker's report, a cancel, a confirmation, an event or a dataset summary.
_Avoid_: Packet, payload

**Message layer**:
What carries messages between rapd3's processes: Redis, or a local file when all of them are on one machine.

**Event**:
A record that something happened to a dataset, a job, a record or a change request, kept in order, so that anyone listening can follow rapd3 as it works. A worker's report becomes an event only when the hub records it. Systems outside rapd3 may instead follow the outlet's dataset summaries.
_Avoid_: Notification, update

**Publisher**:
A program in a site package that passes rapd3's events on to systems that listen somewhere other than the hub. None is written: outside systems read the outlet's records.
_Avoid_: Forwarder, bridge, relay

**Copier**:
The program in a site package that puts each finished result's files where the site's users keep theirs. It is the only part of rapd3 that writes there.
_Avoid_: Archiver, exporter, sync

**Consumer**:
Any person or system that receives rapd3's events and results, including systems outside rapd3 that display them.
_Avoid_: Subscriber, client, listener

### The record

**Record**:
rapd3's permanent account of its work in progress, sessions, datasets, results, projects, samples, users, groups and memberships, and of the ledger of results. Only rapd3 writes it, and no other system reads it: its shapes are rapd3's own.
_Avoid_: Shared record, working store, database (unqualified)

**Outlet**:
The process that follows rapd3's record and writes the records that systems outside rapd3 read, in shapes agreed with them. It is their only writer. When it is behind, those systems wait; processing does not.
_Avoid_: Export, exporter, sync, mirror, publisher

**Outlet record**:
A record the outlet writes for systems outside rapd3: a dataset, a job with its progress and outcome, a result summary or a dataset summary, in a versioned shape those systems know. It can be written again from rapd3's record.
_Avoid_: Shared record, export, copy

**Dataset summary**:
The outlet record of one line on a dataset, ready to show: its newest successful result, or how far its processing has got. The outlet sends it whole, on a stream of its own, each time it changes, and only once it is written. A result summary holds all the figures of one result.
_Avoid_: Strip, notice, card, status

**Record version**:
The number on each outlet record that names the shape it is written in. Systems read the versions they know.
_Avoid_: Schema version, revision

**Record id**:
A record's id in rapd3. rapd3 makes it, or takes it from the record's home where that is a MongoDB object id, so that both systems use the same one. For a home with ids of another form, rapd3 works one out from it, always the same.
_Avoid_: Key, uuid, result id (for any record)

### Data

**Snapshot**:
One or two images taken to judge a crystal before collecting a run. At NE-CAT a pair is two 1° images 90° apart, written as one series. Its standard job answers `characterise` (ADR 0018).
_Avoid_: Screening image, test shot

**Wedge**:
Consecutive images of one dataset taken in one turn of the goniometer: where the turn started, each image's width, and how many images. A snapshot pair is two wedges of one image each; a run is one wedge. The sender gives them, because the master file can't be trusted to (ADR 0018).
_Avoid_: Sweep (that is a run), slice, chunk

**Lattice**:
The Bravais lattice a crystal's cell fits, such as `tP`, as a snapshot can show it. It is not a space group, which needs the intensities of a run.
_Avoid_: Symmetry, space group (for a lattice)

**Run**:
One continuous sweep of images collected from one crystal.
_Avoid_: Sweep, scan, collection

**Multipoint record**:
One request to the collection software that collects a run at each of several points on a crystal. Each point is a full run of its own, recorded as its own dataset (ADR 0017).
_Avoid_: Multipoint run (for a single point), wedges

**Point**:
One place on a crystal where a multipoint record collects a run, numbered from 0 in the order collected.
_Avoid_: Position (that is the sample's place in a puck), site

**Series**:
What the detector writes for one arming: one master file and its data files, with a series id of its own. A run is one series; a multipoint record is one series per point.
_Avoid_: Acquisition, exposure set

**Dataset**:
A snapshot or a run as rapd3 records it, from the start of its collection. It is processed once it is complete. It has its own id, which stays the same wherever its files are kept and however many copies exist.
_Avoid_: Data collection, image set

**Dataset group**:
Datasets judged together, with a summary that updates as members arrive. Can span sessions. Not built yet: a sample's `group_label` only says which samples belong together.
_Avoid_: Merge, merge set, collection

**Picture**:
A photograph of the mounted crystal from the beamline's camera, taken before a collection, with where the beam goes through it and its scale. The hub keeps its own copy (ADR 0024).
_Avoid_: Image (that is a diffraction image), snapshot, crystal image

**Timeline**:
A session's crystals in the order they were mounted, each with its pictures and what was collected from it. The first view of a session's page.
_Avoid_: History, log

### People and samples

**Group**:
A research group: the unit that owns sessions, projects and samples, and decides who may see them.
_Avoid_: Lab, team, account

**Membership**:
That a user belongs to a group, and as what: a member, its PI, its contact, an admin of it, or more than one of these.
_Avoid_: Role (for the membership itself), permission

**Group admin**:
A member who looks after the group's membership: who is in it, and who else is an admin or its contact. Its PI is not one unless made one.
_Avoid_: Owner, manager

**Session**:
A group's block of time at a beamline.
_Avoid_: Visit, beamtime, shift

**Project**:
A group's study of one target, holding what is known about it (sequence, models, expected cell). Not tied to a session: its samples are collected over as many sessions as it takes.
_Avoid_: Experiment, study

**Project file**:
A file kept with a project, such as a model, a sequence or a reference free set. It is never changed under its name.

**Known target**:
A crystal the site itself lists by cell, symmetry and model, such as the thaumatin it tests its beamlines with. Data that match it are fitted with that model unless their project holds its own.
_Avoid_: Standard, reference crystal, test protein

**Known structure**:
A structure already solved, in the PDB or by the same group, that is packed as a dataset's crystal is. It is found by its cell and symmetry, chosen by comparing intensities, and confirmed by the R-free of its model refined in the data.
_Avoid_: Contaminant, hit, identification

**Sample**:
One holder position of a group's material, such as a loop in a puck, belonging to one project at most.
_Avoid_: Specimen

**Crystal**:
One crystal within a sample, when the collection software tells them apart.
_Avoid_: Sample (for a single crystal)

**Filling**:
The samples put in a puck at one time. When the puck is filled again, the earlier filling's samples are no longer current.
_Avoid_: Load, puck record

**Sample sheet**:
A workbook of one group's projects and pucks of samples, for entering or changing many together. What it holds is saved as a person's edit, never as a feed.
_Avoid_: Spreadsheet, upload (for the sheet itself), manifest

**Home**:
The one system where a kind of record is made and changed: rapd3, or a site's own system, of whose records rapd3 then holds copies.
_Avoid_: Master, source of truth

**Connector**:
A program of a site's own, between rapd3 and the system that is home to its records: it brings the records in, and carries changes asked for in rapd3 back.
_Avoid_: Sync, bridge, plugin

**Change request**:
A change asked in rapd3 of a record that has its home elsewhere: it waits until that home accepts or refuses it, and only then does rapd3's copy change.
_Avoid_: Pending edit, draft

**Feed**:
The records a home sends to rapd3 through its connector. A feed keeps up to date the fields it sends, and rapd3 may edit the rest.
_Avoid_: Sync, import, source of truth

**Retired**:
Said of a record that its home has removed, or that someone here has: offered for no new work, but kept for the results that refer to it. Records are retired, never deleted.
_Avoid_: Deleted, archived, inactive

### Places

**Site**:
A rapd3 installation's facility: its beamlines, its senders, its connectors and its pool.
_Avoid_: Beamline (a site can have several), facility, deployment

**Site package**:
The separately installed code that connects rapd3 to one site's systems, such as its sender, its connector and its copier.
_Avoid_: Site file, site adapter, plugin

**Results location**:
The storage location where a site keeps the files a job leaves, under the dataset and the job. Files a result names are kept as long as the result. The other files a program leaves are to be kept for a set time; nothing removes them yet.
_Avoid_: Work directory, output directory, archive

**Scratch area**:
A fast disk of the worker's own for a job to run on, emptied when the job ends. Not built yet: a job runs in its own folder in the results location, and that folder is kept.
_Avoid_: Work directory, temp

**Storage location**:
A named place where datasets and kept job outputs are, such as a beamline's storage or a site's results location. A dataset is found by its storage location and a key within it, and each machine may mount the location somewhere different. A job that reads images runs only on a worker that can read its dataset's storage location. A location may be a directory or another kind of store, such as object storage, and a dataset may be kept in more than one location.
_Avoid_: Volume, mount, disk, tier
