# rapd3

Core of rapd3: the contract, hub, worker, shared runner, command line and web page.

Part of [rapd3](https://github.com/APS-24ID/rapd3). It is under development, and running at NE-CAT beside RAPD 2 as a trial.
To put it on machines that keep it running, see [Running rapd3 as services](../../docs/deploy.md).

## `rapd3 worker benchmark`

Times the processing chain on one NXmx dataset on this machine: `mxi process`, then
`mxi merge`, then DIMPLE. It also hashes every file of the dataset with sha256, which
the worker will do alongside the first job. This is item M0(a) of the
[phase 1 plan](../../docs/research/rapd3-phase1-plan.md). Later, a worker sends the
hub the same report when it joins (decision 24).

```bash
rapd3 worker benchmark /data/sample_1_master.h5 --model model.pdb --hash-alongside
```

- Each pass runs in its own folder in a scratch area, so nothing is written beside the data.
- `--modes cpu,gpu` (the default) runs mxi with and without `--gpu`. `--repeat N`
  runs each mode N times. The first pass reads the files from disk, and later passes
  may find them in the cache.
- DIMPLE runs only if a model is given with `--model` and `dimple` is on the `PATH`.
  Otherwise the report says it was skipped, and why.
- The merged MTZ is checked for free-R flags when gemmi is installed.
- Before the chain, each mode times mxi's starts: `mxi find`, each run a fresh
  process, on the dataset's first 10 and first 20 frames (`--startup-frames N`),
  three warm runs of each (`--startup-repeat N`). The first run has an empty CUDA
  kernel cache, as on a newly set-up machine, and the frames are read once
  beforehand with `mxi readtest`, so a cold disk is not taken for a cold start. The table gives that first run, the
  warm runs, the fixed cost of each start (twice the warm time on N frames, less
  the time on 2N) and the first run's extra. These say what a worker would save by
  starting mxi and its GPU before a dataset's first frame (`anticipated`).
  `--no-startup` skips them.
- The report is written as JSON (kind `benchmark`, version 2) and printed as a table.
  The table gives each mxi step's time, the time to a merged MTZ against the
  30-second target, the whole chain, the time `mxi process` spends outside its
  steps' own times (starting a program for each step), and the hashing.

If a step fails, the table gives the reason mxi printed, for example that Metal on
Apple GPUs reads only 16-bit frames.

## `rapd3 run` and the shared runner

```bash
rapd3 run mxi-reduce --master /data/sample_1_master.h5 --workdir /scratch/job1 --gpu
rapd3 run mxi-reduce --job job.json --workdir /scratch/job2 --set d_min=1.8
rapd3 describe            # the installed pipelines
rapd3 describe mxi-reduce # what one declares: question, programs, settings
```

`rapd3 run` runs one job with a pipeline here, as a worker will:

- The settings are completed with their defaults and checked. A bad setting fails the
  job before anything runs.
- Every program is started through the runner (`rapd3.runner.programs`), which
  records its command line, times, exit status and version, applies a time limit
  (`--timeout`, one hour by default), and keeps settings marked secret out of every
  command, log and result.
- The dataset's files are hashed alongside the job.
- The pipeline's summary, blocks and files become a sealed result, checked as the hub
  will check it, in `result.json`. A partial summary after each step goes to
  `progress.jsonl`.
- The crystal saying no is a `negative` result. A pipeline's own failure, a program
  that times out, an exception or a result the hub would refuse is a `failed` job,
  written to `failure.json` with the step and the reason.

The job file is what a worker writes for each job it runs: a `job_id`, a `requester`
by id, `settings`, a `dataset` with its master file and image range (left out for a
pipeline that reads no images), and `inputs`, the other files the pipeline `needs`:
another job's result file by role, or a project file. Each input is checked against
its sha256 before anything runs, and is recorded in the result's provenance by job
and role, or by project and name, never by path; the jobs it came from are the
result's lineage.

## rapd3 on one machine: `rapd3 start` and `rapd3 process`

```bash
rapd3 start --gpu                                   # the hub and a worker; Ctrl-C stops them
rapd3 process /data/sample_1_master.h5              # queue mxi-reduce and follow it
rapd3 process /data/sample_2_master.h5 --set d_min=1.8 --no-follow
rapd3 process /data/sample_3_master.h5 --model apo.cif  # keep a model: DIMPLE follows
rapd3 refine <job or result id> --model apo.cif     # DIMPLE on a reduction already done
rapd3 refine <job or result id> --model apo.cif --free-set apo-refined.mtz  # its free set
rapd3 worker start second --takes mxi-reduce -j 8   # another worker on this machine
rapd3 verify --local ~/.local/share/rapd3 <result id> # check a result back to the data
```

### MongoDB on one machine

The hub keeps its record (datasets, jobs, results, the ledger, the event log,
project files and the pool) in MongoDB (tested with 9.0), run as a replica set so that
each change and its events are written in one transaction. On one machine that is
a one-node replica set, listening on this machine only:

```bash
# macOS
brew tap mongodb/brew && brew install mongodb-community
# Rocky or Red Hat 9, Ubuntu: mongodb-org from MongoDB's own repository, as in
# https://www.mongodb.com/docs/manual/administration/install-on-linux/
```

In its configuration file (`/etc/mongod.conf` on Linux,
`$(brew --prefix)/etc/mongod.conf` on macOS) keep `net.bindIp: 127.0.0.1` and add

```yaml
replication:
  replSetName: rs0
```

then start it (`sudo systemctl enable --now mongod`, or `brew services start
mongodb-community`) and make the replica set once:

```bash
mongosh --quiet --eval 'rs.initiate({_id: "rs0", members: [{_id: 0, host: "127.0.0.1:27017"}]})'
```

`rapd3 start` then finds it at `mongodb://127.0.0.1:27017/?replicaSet=rs0` and
keeps its record in the database `rapd3`. Give another with `--mongo URL` and
`--database NAME` (or, for a folder not used before, `$RAPD3_MONGO` and `$RAPD3_MONGO_DATABASE`); the
folder remembers them in `store.json`, without any password, for later commands and
`rapd3 verify --local`, and what it remembers wins over the variables. An address
names its user, `mongodb://rapd3@host:27017/?replicaSet=rs0`, and the password is
read from `~/.config/rapd3/mongo-rapd3.password` (mode 600) or
`$RAPD3_MONGO_PASSWORD`. A database belongs to the folder that first used it, as
the result files are in that folder; another folder is refused.

rapd3 can also keep its database on a replica set that other systems share. It
needs a user with the `readWrite` role on its own database and nothing more: no
cluster-wide or admin privileges, and no change stream beyond its own database.
Name the replica set, the user's database and any TLS in the address, as MongoDB
takes them:

```bash
rapd3 start --database rapd3 \
  --mongo 'mongodb://rapd3@db1:27017,db2:27017,db3:27017/?replicaSet=NAME&authSource=rapd3&tls=true&tlsCAFile=/path/ca.pem'
```

MongoDB's database is what to back up: `mongodump --db rapd3 --out <folder>`, and
always before upgrading rapd3, which moves documents to a new shape when the hub
next starts and cannot move them back. A worker needs no MongoDB.

To keep it running, put `rapd3 service install --now --` before the command as you would
type it. It becomes a service that runs as you and starts at boot: a systemd user unit on
Linux, once an administrator allows it, or a launchd daemon on macOS, which an administrator
puts in place with the commands it prints. On your own Mac, `--at-login`
starts it when you log in instead, with no administrator:

```bash
rapd3 service show -- start --gpu           # what it would install
rapd3 service install --now -- start --gpu  # write it and start it
rapd3 service status                        # whether each service is running
rapd3 service restart hub                   # as after an upgrade
rapd3 service logs hub -f                   # follow its log
rapd3 service uninstall hub --now           # stop it and remove it
```

The hub, the outlet, a worker and a site's programs can each be one; see
[Running rapd3 as services](../../docs/deploy.md). Each is started again 10 s after it
stops for any reason, so the hub may start before MongoDB does. It runs with the PATH of
the shell that installed it, so it finds the same programs. The hub's log is
`logs/hub.log` in the data folder, rotated at 10 MB. Upgrading rapd3 upgrades the
database when the hub next starts; back it up first, as above. A hub that crashed leaves
its lock behind; the next one takes it over.

An important job can wait a little for the best worker rather than go at once to
a slower one: `rapd3 start --hold mxi-reduce=20 --hold-priority 5` holds jobs of
priority 5 and above up to 20 s for a busy worker of the best rank.

`rapd3 process` records the file under the storage a worker reads it from (its
`--storage NAME=MOUNT`): of those whose mount holds the file, the narrowest, so a
dataset a sender already signalled is found again, not recorded twice. A file under
none of them is recorded under `local` by its whole path.

The HDF5 files are opened unlocked: rapd3 only reads them, and network storage such
as NFS often cannot lock a file. The programs rapd3 starts are given
`HDF5_USE_FILE_LOCKING=FALSE` unless the environment already sets it. mxi's
Apple-GPU steps take 16-bit frames only, so `mxi-reduce` finds spots in and
integrates frames of more bits (an EIGER2 writes 32) on the CPU, even with `--gpu`.

`rapd3 process` prints each step as the hub records it. With `--model`, it first
keeps the model as a project file; the rule `dimple-after-reduce` (below) then queues
`dimple-refine` on the reduction's merged data, which waits for the reduction and starts
as soon as it succeeds:

```
9ins.cif: kept in project 6b1f79d6cf6e9dbcba911706
job 6b1f79d65d2ca3a965ae8168 queued: mxi-reduce on ins10_1_master.h5 (dataset 6b1f79d65d2ca3a965ae8167)
job 6b1f79d65d2ca3a965ae8169 queued by dimple-after-reduce@1.1: dimple-refine with 9ins.cif, once it succeeds
-- job 6b1f79d65d2ca3a965ae8168
23:08:38  queued
23:08:38  started on local (attempt 1)
23:09:13  index done: 164,173 spots, 98% indexed
23:09:29  integrate done: mosaicity 0.080°
23:09:33  scale done: I 2 3, 77.88 77.88 77.88, 1.26 Å, 100.0% complete, CC½ 1.000
23:09:34  succeeded: I 2 3, 77.88 77.88 77.88, 1.26 Å, 100.0% complete, CC½ 1.000
          result 6b1f7a0ef527efa5d4fadc7e
-- job 6b1f79d65d2ca3a965ae8169
23:08:38  queued
23:09:34  started on local (attempt 1)
23:09:49  succeeded: R 0.194, R-free 0.202, 1.26 Å, rigid body, 3 blobs, largest 3.5σ 13 Å³
          result 6b1f7a1d1d41374af4522b43
```

**DIMPLE with nobody asking.** While this machine's project holds a model,
every standard reduction (each `rapd3 process`) is followed by `dimple-refine`
on its merged file, proposed by the planner rule `dimple-after-reduce` and
waiting for the reduction: the newest model, with the newest free set kept for
it. `rapd3 start --without-rule dimple-after-reduce` turns it off. Where a worker takes
`sherd-place`, that is queued beside it, one step lower in priority (ADR 0027).

```bash
rapd3 project add apo.cif                                  # a model
rapd3 project add apo-refined.mtz --kind free_set --for apo.cif
rapd3 project files
rapd3 process /data/sample_4_master.h5                     # mxi-reduce, then DIMPLE
```

`rapd3 process --model apo.cif [--free-set apo-refined.mtz]` keeps them first.

The planner (`rapd3.planner`, ADR 0004) tells each rule found by the
`rapd3.rules` entry point of the hub events it listens for, and queues the jobs
it proposes as the rule's, `{"kind": "rule", "id": "<name>@<version>"}`, which the
result's provenance keeps. A rule reads the records through a read-only view
and keeps no state; one that raises is recorded as a `rule.failed` event. Eight come with
rapd3: `reduce-when-complete`, `characterise-when-complete`, `dimple-after-reduce`,
`fit-known-target`, `find-known-structure` and `fit-found-structure` (below),
`draw-dimple-pictures`, which has a worker with Coot draw DIMPLE's largest sites
(ADR 0028), and
`compare-integrations`, which queues the other integrations of a run at priority −10 when
its standard one ends (ADR 0024), for pipelines some worker takes by name in `--takes`;
`--min-priority 0` keeps a worker from them;
`--without-rule NAME` turns one off, and may be repeated. `--rule-options FILE` gives the
site's options for them, as TOML with a table for each rule; a rule's `settings` go to the
jobs it proposes. A beamline's own values for a snapshot's strategy (ADR 0025), for example:

```toml
[characterise-when-complete.settings]
beam_centre = [155.0, 163.0]          # mm along the detector's fast and slow axes

[characterise-when-complete.settings.hardware]
distance_limits = [150, 1000]         # mm
min_exposure = 0.005                  # seconds an image
max_speed = 90                        # degrees a second
min_transmission = 0.1                # percent
min_oscillation = 0.05                # degrees
max_time = 300                        # seconds a collection
guessed = ["max_speed", "max_time"]   # given above, but not confirmed
```

The plans use the limits named in `guessed`, and the website still warns that they are
guesses. Take each out once it is confirmed.

**Crystals the site knows.** `fit-known-target` places a site's own model in data whose
cell and symmetry are those of a target it lists, such as the thaumatin a beamline is
tested with: DIMPLE and sherd, whatever the file is called. It lists none until told to.
Keep each model in a project of its own, by any new id of 24 hexadecimal digits, not in
the hub's: every dataset would be given that one.

```bash
rapd3 project add thaumatin.cif --project 7a0000000000000000000001
```

```toml
[[fit-known-target.targets]]
name = "thaumatin"
cell = [57.8, 57.8, 150.0, 90, 90, 90]
space_group = "P 41 21 2"
project_id = "7a0000000000000000000001"
model = "thaumatin.cif"

[[fit-known-target.targets]]
name = "insulin"
cell = [78.0, 78.0, 78.0, 90, 90, 90]      # the cubic crystals
space_group = "I 21 3"                     # data called I 2 3 match too
project_id = "7a0000000000000000000001"
model = "insulin.cif"
```

Each edge may differ by 2% (`within = 0.02`) and each angle by 2°. A dataset whose
project holds a model is left to `dimple-after-reduce`.

**Crystals nobody has named.** `find-known-structure` looks for a structure already solved
of the same cell and symmetry (ADR 0030): first among the models refined earlier on the
same group's data, then in the PDB. A worker with `rapd3-pipelines` compares them with the
data (`find-structure`), and `fit-found-structure` has sherd fit the one found, so some
worker must take `sherd-place`. The dataset's page then says "Already published", with the
entry, or "Placed, not confirmed".

The PDB is looked in only if the hub is started with `--find-structures`. The hub then
needs to reach `files.wwpdb.org`, `cdn.rcsb.org` and `search.rcsb.org` over HTTPS. It keeps
a table of the PDB's cells in `pdb/` of its data folder, made anew each week (44 MB
fetched), and the entries it has fetched in `projects/706462000000000000000000`. Entries'
ids go outside; a crystal's cell does only when the table is missing or over 14 days old,
and data never do. `--without-rule find-known-structure` turns all of it off.

```toml
[find-known-structure]
within = 0.05                 # how far an edge may be from an entry's; 0.05 at most
bad_r_free = 0.4              # a model somebody gave has not fitted above this

[find-known-structure.settings]
keep_waters = false           # take the entry's waters out of the model
```

**Signals from a beamline.** A site's sender adds a `signal.dataset` to the
`signals` stream for each change in a collection (signalling note, section 3),
as a Redis user that may add signals and do nothing else (`rapd3 redis --sender
USER` prints it). The hub acts on each one:

| State | The hub | Event |
|---|---|---|
| `anticipated` | Notes what is coming, not as a dataset; it expires after 30 minutes with no `started` | `dataset.anticipated` |
| `withdrawn` | Drops it | `dataset.withdrawn` |
| `started`, `progress` | Records the dataset as collecting; no jobs | `dataset.collecting`, `dataset.progress` |
| `complete` | Records the dataset as complete. For a `run`, the rule `reduce-when-complete` queues the standard `mxi-reduce`, and `dimple-after-reduce` follows as before; for a `snapshot`, `characterise-when-complete` queues the standard `mxi-characterise`, with the wedges the sender gave (ADR 0018) | `dataset.complete` |
| `aborted` | Records it as aborted; no jobs yet | `dataset.aborted` |

A signal behind the dataset's state, such as a repeat, is dropped, so a signal
delivered twice changes nothing; `complete` after `aborted` corrects it. A
dataset is known by the sender's source and record id, or else by its storage
location and path; a path held by another collection's dataset is not taken for
this one's. A signal the hub cannot act on (no kind, or a kind other than `run` or
`snapshot`; no files; a path another collection's dataset holds) is recorded as a
`signal.refused` event with the reason. The job's dataset is read from the sender's named storage location, so a
worker must be started with it: `--storage beamline-data=/data`, say. `--storage` takes the
place of the default (`local=/`, and on the hub's machine `projects=` the data folder's
`projects`), so name everything the worker is to read.
After a restart the hub acts again on what it had read and not acknowledged.

Projects are records (`/projects`), but the planner does not use them yet: for every
dataset it takes the models of this machine's own project, whose id is made once and kept
in `project.id` in the data folder. `rapd3 refine`, `rapd3 project add` and `rapd3 project
files` take another with `--project`; the rule does not look there. Project files are kept in `projects/<project
id>/<name>`; the same file again changes nothing, and a different file under a
name already used is refused, so a result's provenance always names the bytes it
was made from.

Everything is kept in one folder (`--data`, default `~/.local/share/rapd3`, or
`$RAPD3_DATA`): `store.json` (the database's address and name), `bus.db` (the local message
layer), `results/`, `files/` (sent by workers), `projects/`, `project.id`, `logs/` and,
while the hub runs, `hub.json` and, with sign-in, `hub.key`. Only one hub runs
on a folder, and on a database. It listens on
`http://127.0.0.1:8730` (`--port`), on this machine only unless sign-in is on, apart from what workers
on other machines need (`--workers-listen`); both are below. It writes its address to `hub.json` in the folder, where `rapd3 process` and
`rapd3 worker start` find it (or give `--hub`). Without `--redis`, workers share
the hub's local message layer, so they run on its machine. `rapd3 worker start
--upload` behaves as a worker on another machine: it sends its result files to
the hub over HTTP instead of writing them to the results location, and fetches
inputs it cannot read from the hub.

## The hub: `rapd3.hub`

- **The store** is MongoDB (ADR 0015), a collection per kind of record
  (`rapd3.hub.models`). `open_store(url, database)` makes the indexes and moves
  documents of an older shape forward: each document carries its shape version,
  `v`, and `rapd3.hub.store.SHAPES` holds the steps between versions, so
  upgrading rapd3 upgrades the store. A database with documents newer than this
  rapd3 knows is refused. Each change runs in one transaction, run again if
  MongoDB asks (after an election, say), with every write majority-acknowledged
  and journalled.
- **One hub per database.** The hub holds a lock in the database, a 15 s lease it
  renews every 5 s, timed by the server's clock; every transaction it writes first
  touches the lock where it names this hub, so a hub that has lost its lock can
  never commit, and stops.
- **Datasets** get their own ids. A repeated signal finds the same dataset, by
  the sender's own dataset id or by its original location; a new location is
  recorded as a copy.
- **Jobs** are always in one condition: queued, running, succeeded, negative,
  failed, lost or cancelled. Settings are checked against the pipeline's before a
  job is queued. A job may wait for another, and is cancelled if that one ends in any way
but `succeeded`, a `negative` answer included. A job whose worker is stopped while
running it is queued again. A job may name in `supersedes` a wrong result it is run to
correct, on the same dataset and question (ADR 0007). A lost job is queued again once as a new attempt, then ended.
- **Reports** are taken only from the worker holding that attempt of the job; a
  repeated final report changes nothing, and a late one from a worker that lost
  the job is answered with a cancel.
- **A result** is checked as `rapd3 verify` checks it, against every file it
  names, before it is recorded. One that fails the check is not recorded, and its
  job ends failed at step `result`. An accepted result goes into the ledger, a
  collection in the database, which `rapd3 verify --ledger` reads.
- **Every change writes its event** in the same transaction, to the ordered event
  log, and then onto the `events` stream. An event's number comes from a counter
  every such transaction writes, so two cannot commit at once: numbers follow the
  order of commits, with no gaps, and a reader that has seen number n never later
  finds a new event below it.
- **Giving out jobs** (`rapd3.hub.dispatch`): each job that can start goes to the
  idle worker with the best rank, then the one idle longest, among those that take
  its pipeline, read its dataset's storage location and accept its priority.
  Heartbeats show which workers are alive; a job past its time limit is stopped
  and fails with "time limit"; a cancel not answered in 30 s ends the job anyway.
  A job no free worker can take stays queued and says why, on the job and in a
  `job.waiting` event when the reason changes: workers that take it are busy or
  offline, or none in the pool can, with each worker's reason (`mxi 1.2.0 is
  below 1.3.5`, `does not read beamline`). A worker's program versions changing,
  or falling below a pipeline's minimum, is a `pool.versions_changed` event.

Record ids are MongoDB object ids (`rapd3.ids`), made without a MongoDB client.

### Its HTTP interface (`rapd3.hub.api`)

JSON under `/api/v1/`, described at `/api/v1/openapi.json`; the paths below are
under it, and the addresses outside it are left for the website. `POST /datasets`
and `POST /jobs`; `GET /datasets`, newest first, filtered by `state`, `kind`,
`beamline`, `session_id`, `sample_id`, `project_id` and `since`, in pages (`limit`, and `before` set to the
page's `next`); `GET /datasets/{id}` and `/datasets/{id}/processing`, the
dataset with every job on it, each with its result's key figures and the jobs
that took its result as an input (`used_by`, as DIMPLE takes a reduction's);
`GET /processing`, the same for a page of datasets, with `/datasets`'s filters;
`GET /status`, each beamline's newest datasets and what needs attention, and
`GET /queue`, the jobs in the order they are given out;
`GET /jobs`, `/jobs/{id}` and `POST /jobs/{id}/cancel`; `GET /results/{id}` and
its files at `/results/{id}/files/{name}`; `GET /ledger` and `/ledger/head`; the
event log in pages at `GET /events?after=`, also only a dataset's or a job's
(`dataset_id`, `job_id`), or live as Server-Sent Events at `GET /events/stream`, resuming from `Last-Event-ID` and filtered by `job_id`,
`dataset_id` and `kind` (repeatable; `kind=job.` is every `job.*` event). Every
other read but a file's carries the event log's head, read just before it, in the
`Rapd3-Event-Seq` header: a page reads its state, then follows the stream from
there and misses nothing. `POST /pool/workers/{name}` adds a worker and shows its
token once; the hub keeps only its hash. A worker uploads a result's files with
`PUT /jobs/{id}/{attempt}/files/{name}` and its token, which works only for the
job it holds. Reads never wait on writes: each reads one snapshot of the database.

`GET /results/{id}/context` gives a result's job, dataset and place in the ledger. A
project's files are at `/projects/{id}/files`, each read and kept (`PUT`) at `/{name}`.
`GET /pool/workers` lists the workers, `DELETE /pool/workers/{name}` removes one, `POST
/pool/workers/{name}/join` makes a one-time token and `POST /join` spends it. A group's
sample sheets are under `/groups/{id}/sample-sheet/` (`read`, `now`, `check`, `save`,
`download`, `uploads`). `/connector` is what a connector uses, `/connectors` lists, adds
and removes them, and `/change-requests` holds the changes asked of other systems, each
with `/withdraw` and `/dismiss`. Signing in is `GET /sign-in`, and out `POST /sign-out`.
The whole can be read at `/api/v1/docs`.

**People and samples** (`rapd3.hub.records`, their fields in `rapd3.hub.people`).
`/groups`, `/sessions`, `/projects` and `/samples` each take `GET` (a list, filtered
by `group_id` and, where it applies, `project_id`, `session_id` or `beamline`) and
`POST`; `/{id}` takes `GET` and `PATCH`, and has `POST /{id}/retire` and `/restore`
and `GET /{id}/history`, every change with the values before and after, and who made
it. Records are retired, never deleted. A record that came through a connector names the fields its own system keeps in
`fed`. A change to one of those is asked of that system: the answer is 202 with the change
that waits, listed at `/change-requests`, or 409 if no connector is there to ask or it
does not take that change. The other fields are changed here at once. `GET /datasets` and `/processing` take `project_id`, for the
datasets of a project's samples. `/users` has the same addresses; a
group's members are at `/groups/{id}/members`, and a user's groups at
`/users/{id}/groups`. These answer only where the hub knows who asks, so with sign-in on;
otherwise 403. The rules for what a group's members may see are written
(`rapd3.hub.access`) but not yet applied to people who sign in: everyone in `allow` sees
everything, as staff do. Until that changes, **let in only staff on a hub whose records a
connector fills, and do not fill them on a hub without sign-in that others can reach**.

**Sample sheets.** `rapd3 samples download FILE --group ID` writes a group's projects and
pucks as an `.xlsx` sheet (`--blank` for an empty one, `--puck NAME` for some). `rapd3
samples check FILE --group ID` says what saving one would change and writes nothing;
`rapd3 samples save` saves all of it or nothing, or the good rows with `--leave-out`.
`--session ID` puts the samples in a session; `--same PUCK` and `--new PUCK` say whether a
puck already there is being corrected or was filled again.

**Connectors** (ADR 0021, [writing one](../../docs/connector.md)). A connector is a
program that joins rapd3 to the system a site's people and samples live in. `rapd3
connector add NAME --token-file FILE` gives it a token (a new one ends the one before),
`rapd3 connector list` shows when each was last heard and what waits for it, and `rapd3
connector remove NAME` ends its token and refuses what waits; its records stay. `rapd3
connector check --token-file FILE` tries one out against a stand-in for the hub: join it
to a test copy of your system only.

Every address outside `/api/` is the website (`web/` in the repository), whose
built files the wheel carries in `rapd3/web/static/`: the hub sends a file that is
there, and `index.html` for any page address, such as `/datasets/{id}`. A rapd3
built without the website says so at `/`.

**Sign-in** is off unless `rapd3 start --sign-in FILE` names a settings file
(TOML: `issuer`, `client_id`, `allow`, `public_url`, and if wanted `scopes` and
`session_hours`, 12 unless given; `rapd3.hub.sign_in`). The
hub is then a client of that OpenID Connect provider: authorization code with
PKCE, confidential if `~/.config/rapd3/oidc-CLIENT_ID.secret` (mode 600) or
`$RAPD3_OIDC_CLIENT_SECRET` gives a secret. It checks the ID token's signature
against the provider's keys and its claims, lets in only the subjects in
`allow`, keeps none of the provider's tokens, and gives the browser a session in
an `HttpOnly`, `SameSite=Lax` cookie. Every address under `/api/v1/` then needs
that session, except `/health`, `/me`, signing in and out, and the addresses
a worker or a connector uses with its own token; a write that comes with the cookie must come from the site itself.
The command line on the hub's machine sends the key the hub writes at each start
to `hub.key` in the folder (mode 600). Only with sign-in may the hub also serve
everything over HTTPS on another address, `--listen HOST:PORT` with `--tls-cert`
and `--tls-key`, where `public_url` is that address.

## The message layer: `rapd3.bus`

Streams with consumer groups and keys that expire, as Redis has them, with
rapd3's envelope on every entry (`rapd3-redis-signalling.md`). `LocalBus` keeps
them in one SQLite file for a single machine; `RedisBus` keeps them in Redis or
Valkey, for workers on other machines: one server, or a master and its replicas
behind Sentinel, as NE-CAT's shared Redis is (decision 39, amended 2026-12-20). One
test suite runs on the local back end, one Redis server and a master with two
replicas behind three Sentinels, the whole hub-and-worker suite included.

```bash
rapd3 redis --site necat                     # what an admin runs once on every server
rapd3 start --redis redis://rapd3-hub@HOST:6379/0 --site necat
rapd3 start --redis redis+sentinel://rapd3-hub@S1:26379,S2:26379,S3:26379/MASTER/0 \
    --site necat --workers-listen 0.0.0.0:8731 --tls-cert hub.pem --tls-key hub.key
rapd3 pool add-worker dimple-box             # a one-time token, and the ACL commands
# an administrator runs those commands on every Redis server; then, on the worker's machine:
rapd3 worker start dimple-box --hub https://HUB:8731 --ca ca.pem --join TOKEN \
    --takes dimple-refine --upload
```

- **Addresses.** `redis://[USER@]HOST[:PORT][/DB]` is one server.
  `redis+sentinel://[USER@]S1[:PORT],S2,S3/MASTER[/DB]` is the Sentinels (port
  26379 unless given) and the name they know the master by: every operation goes
  to the master, and after a failover the client asks the Sentinels again and
  carries on with the new one. If the Sentinels ask for a password of their own,
  add `?sentinel_user=NAME` to the address and keep the password in
  `~/.config/rapd3/sentinel-NAME.password` (mode 600) or `$RAPD3_SENTINEL_PASSWORD`;
  workers are given it as they join. The NE-CAT sender takes the same addresses in
  its site file's `[rapd3] url`, with `sentinel_password_file`.

- **TLS** is turned on by settings alone; NE-CAT runs without it for now (decision
  39, as amended), and turning it on later needs no change to rapd3. `rediss://`
  and `rediss+sentinel://` use TLS, to the Sentinels and the servers alike.
  `?sentinel_tls=no` (or `yes`) sets the Sentinels apart from the servers, for
  Sentinels that also serve clients on a port without TLS. Certificates are
  checked against `--redis-ca` (a worker's `--redis-ca`, else its `--ca`; the
  sender's `ca`). Where Redis asks clients for a certificate (`tls-auth-clients
  yes`, Redis's default once TLS is on), give `--redis-cert` and `--redis-key` to
  `rapd3 start` and `rapd3 worker start` (a worker keeps them with what it was
  given on joining), and `cert` and `key` to the sender. Sentinels give the master
  by its IP address, so a certificate must name the address as well as the
  hostname; if NE-CAT's name only hostnames, add `?check_hostname=no` (the chain
  is still checked against the authority), and the Sentinels need `sentinel
  tls-verify-hostnames no` or `tls-expected-peer-name` for their own connections.
  The tests run all three ways (TLS everywhere with client certificates, Sentinels
  without TLS for clients, certificates naming a hostname only), each through a
  failover. Without TLS, Redis passwords cross the network in the clear.

- **Workers on other machines.** `rapd3 pool add-worker NAME` prints a one-time
  token, good for 24 hours, of which the hub keeps only the hash, and, on Redis,
  the commands that make the worker's Redis user (below). The worker spends the
  token with `--join` on its own machine and is given its HTTP token and its Redis
  user and password, which it keeps in `~/.config/rapd3/worker-NAME.json` (mode
  600), so later starts need neither `--hub` nor `--ca`, only the name and the
  options that say what it does (`--takes`, `--storage`, `--gpu`, `-j`, `--rank`,
  `--upload`), which are not kept. The steps, in order, are in
  [Adding a worker](../../docs/deploy.md#adding-a-worker). `rapd3 pool remove-worker
  NAME` ends its tokens and prints the commands that delete its Redis user. The
  hub serves such workers on a second address, HTTPS only, with nothing but `/health`, joining
  and the files of the job a worker holds (decision 36): no record, list,
  result or event is served there, and everything else stays on localhost unless
  sign-in is on (`--listen`, above). If Redis is reached at another address from the workers than from the
  hub, give it with `--redis-for-workers`; `--ca` checks both the hub's and
  Redis's certificates. Certificates must pass a strict check (Python 3.13 makes
  it the default): the authority's certificate needs `keyUsage` with
  `keyCertSign`, and the server's needs its names in `subjectAltName` and an
  `authorityKeyIdentifier`, as a proper CA gives; a bare `openssl req -x509`
  authority is refused.

- **Users.** Every process connects as its own Redis user, made by an
  administrator. `ACL SETUSER` is not replicated, so each user is made on every
  server, the master and each replica, and saved there with `ACL SAVE` (or
  `CONFIG REWRITE` where users live in `redis.conf`); a user made on the master
  alone is unknown after a failover. The hub's user and any sender's come from
  `rapd3 redis`, their passwords in `~/.config/rapd3/redis-<user>.password` (mode
  600) or `$RAPD3_REDIS_PASSWORD`, never on a command line. A worker's user,
  `rapd3-<site>-worker-<name>`, may use its own `jobs:`, `control:` and
  `worker-events:` streams and `hb:` key and nothing else, deleting only that key
  as it stops (ADR 0014; an ACL selector, so Redis 7 or Valkey 7.2 at least).
  `rapd3 pool add-worker` makes its password, keeps it on the hub's machine in
  `~/.config/rapd3/` (mode 600) until the worker joins, keeps only its sha256 in the
  store, makes the worker's consumer groups, and prints the exact `ACL SETUSER`
  line, with the password as its sha256 (`#...`), and `ACL SAVE`, naming the
  servers the Sentinels know. On a server that keeps its users in `redis.conf`, run
  `CONFIG REWRITE` in place of `ACL SAVE`. On Redis 7.2 or newer, and Valkey, a user may also
  name its client with `CLIENT SETINFO`; Redis 7.0 and 7.1 refuse a rule naming
  that command, so the printed line gives it only when every server the hub can
  ask is 7.2 or newer, and `rapd3 redis` prints a sender's user in both forms.
  A worker cannot join before that: joining, or `rapd3 worker start NAME` on the
  hub's machine, without a password waiting is refused with 409. The hub's own worker in `rapd3 start` shares the hub's
  connection. Any other on the hub's machine joins with its token too (`--hub
  http://127.0.0.1:8730 --join TOKEN`): without it nothing is kept, and its next start is
  refused. The hub's user may not make or delete users, only read them: every
  minute, and at once after a failover, it asks each server whether it knows each
  worker's user, and warns, naming the servers and workers, when one does not, and
  hourly while that lasts.
- **Restarts and failovers.** Every operation waits and retries for up to a
  minute while Redis is away or the Sentinels move the master. A restarted server
  keeps what its append-only file kept. A failover may lose the master's last
  writes, since replication is asynchronous; no result is lost, because the hub
  records a result in its own store before confirming it and a worker sends
  `job.finished` again until confirmed (ADR 0014). The tests kill Redis, and kill
  the master behind Sentinel, between a `job.finished` and its `job.recorded`,
  once with the finish replicated and once with it gone from the new master: each
  time the result is recorded once and verifies. A beamline's sender sends the signals of
  its last 10 minutes again after a change of master, and the hub drops those it has; the
  outlet does as much for its summaries. No message waits for a replica to confirm it. The hub notices a restart or a
  failover by the master's run id and gives workers one heartbeat expiry before
  judging any job lost. Killed during mxi's integration, a single Redis came back
  in 3 s and the run finished without a lost job.
- **Housekeeping.** The hub trims `signals` and each report stream as it reads it, and
  `events` by age, keeping 7 days.

## The outlet: `rapd3 outlet`

A service of its own beside the hub (ADRs 0016 and 0019). It follows rapd3's
database by change stream and writes four kinds of record for systems outside
rapd3 into a database of its own on the same replica set (default
`rapd3_outlet`):

- `rapd3_summaries`: one line on each dataset, ready to show: its newest successful
  reduction or characterisation, or how far processing has got. Each time one
  changes, it is also sent whole, as an `outlet.summary` message on the stream
  `<prefix>outlet`, which keeps about `--stream-max` (100,000) of them.
  `--summaries-database` keeps this collection in another database of the replica
  set, such as its reader's own.
- `datasets`, `jobs` (updated in place while a job runs) and `result_summaries`,
  for nightly readers. They are not sent on the stream.

**The shapes are a proposal, pending remote's developers.** They are published
as JSON Schema in `src/rapd3/outlet/schemas/`, one per kind and version, each
naming its collection and its page on rapd3's website (`x-rapd3-page`); the
tests check what the outlet writes against them.

```bash
rapd3 outlet --data ~/.local/share/rapd3 --redis redis://rapd3-outlet@HOST:6379/0
```

- Each record and the change stream's resume token are saved in one
  transaction, with a sequence number that rises in commit order. A record
  whose content has not changed is not written again, so a change seen twice
  does no harm.
- Summaries are sent after the commit, at least once: on starting, the outlet sends
  every summary past the last one it sent. It also looks for summaries Redis took and then
  lost, as when a master is replaced, and sends those again: with each heartbeat the
  newest, and after a change of master its last 2,000, twice. They have a sequence of their own. A
  reader ignores one no higher than that of the summary it holds, and on a gap
  reads the summaries past the last one it handled. Their `msg_id` is `outlet-<seq>`.
- It writes from when it was first started, with no backfill.
- Every record carries `series_unique_id`, the detector's unique id for the
  series, by which a reader matches rapd3's records to the data it knows.
- Its heartbeat, `<prefix>outlet:hb`, says how far behind rapd3's newest change
  it is and the last summary written and sent. `/api/v1/health` shows it under
  `outlet`, with a warning when it has been silent for a minute or is more than
  five minutes behind. The key never expires, so the hub tells a stopped outlet
  from one never switched on.
- With `--hub-redis`, its heartbeat is also set in the hub's own message layer, when
  `--redis` is another, so that the hub can show it.
- Its MongoDB user reads rapd3's database and writes the outlet's, and the one
  `--summaries-database` names. Its Redis user adds to and reads its own stream, and sets
  its heartbeat. `rapd3 redis` does not print it; an administrator makes it on every
  server (without `+client|setinfo` before Redis 7.2):

  ```
  ACL SETUSER rapd3-outlet reset on resetchannels ~rapd3:SITE:outlet -@all +ping +hello +client|setname +client|setinfo +xadd +xrange +xrevrange "(~rapd3:SITE:outlet:hb +set)" >PASSWORD
  ```

## What runs where: `GET /api/v1/infrastructure`

The hub, its database's members, its message layer, its workers with their machines
and programs, and the services beside it, for the website's Infrastructure page. A
beamline's sender (`sender:hb`) and the outlet (`outlet:hb`) each set a heartbeat in
the hub's message layer every 10 s; one silent for a minute is shown as stopped, and
one that never set any as not heard from. Addresses are given without users. A
sender whose Redis user may only add signals sends them as before and is not shown: the
user `rapd3 redis --sender` prints is one. To have it shown, an administrator also gives it
its heartbeat key, on every server, and saves it:

```
ACL SETUSER USER "(~rapd3:SITE:sender:hb +set)"
```

## The worker: `rapd3.worker`

It says what it takes and reads, waits on its own stream, and runs each job as a
`rapd3 run` child process. A job's input files (another job's result file, a
project file) come in the offer with their sha256: the worker reads each from a
storage location it reads, or else fetches it from the hub
(`GET /jobs/<job>/inputs/<name>`, with its own token, for the job it holds). It runs each job as a
`rapd3 run` child process in its own process group, so a crash cannot take the
worker with it and a cancel stops every program the job started. It sends each
step, renews its heartbeat, and acknowledges a job only once the hub has recorded
its result. Offers left from before a restart are given back, not run.

At start, and every hour while idle, it finds each pipeline's programs on the
machine with their versions (`rapd3.worker.probe`). It takes only the pipelines
it can run, and tells the hub why not for the rest: a program not found, below
the wrapper's minimum version, or no GPU. A change goes to the hub at once.

## The contract: `rapd3.contract`

The records that cross a boundary, each with a version
([what a result holds](../../docs/research/rapd3-result-summary.md), ADRs 0007 and 0008).

- **Summaries.** `reduce/1`, `fit-ligand/1` and `characterise/1`, Pydantic models built from shared parts
  (`Statistics`, `Resolution`, `CellSymmetry`, `Processing`, `Negative`, `FileRef`).
  `validate_summary(name, data)` checks a final summary, which on success needs every
  part; with `partial=True` it checks a summary sent in progress by type only. A figure a
  program did not report is stored as `null`.
- **File roles.** Each question's roles, when each is required, and a check of each
  role's hand-over format, read with gemmi: for example, `merged` is a merged MTZ with
  a `FreeR_flag` column, and `model` is mmCIF with atoms.
- **Display blocks.** `keyvalue`, `table`, `plot`, `image`, `text` and `viewer3d`, with
  a limit of 256 KB for a result's blocks together.
- **Results.** `seal(document)` sets the input hash and the record hash, both sha256
  over RFC 8785 canonical JSON. The record hash covers the whole stored document,
  display blocks included, except `record_hash` and `annotations`.
  `check_result(document, files)` lists every reason the hub would refuse a finished
  job's result.
- **The ledger.** An append-only chain of record hashes. The hub keeps it in its database;
  `rapd3 verify --ledger` also reads one from a JSON Lines file.

## `rapd3 verify`

Checks a result back through its lineage to the data:

```bash
rapd3 verify result.json --results results/ --ledger ledger.jsonl \
    --storage results=/mnt/rapd3-results --projects projects/
```

- Recomputes each result's record hash and input hash from the stored document, and
  checks its summary against its version.
- Checks each file against its sha256 where this machine can read it. `--storage
  NAME=ROOT` says where a storage location is mounted, `--hub-files` where the hub
  keeps the files workers sent it.
- Follows each input result (from the documents in `--results`) back to the
  diffraction data, whose files it hashes (`--no-data` skips that), and checks project
  files in `--projects`.
- Checks the result's place in the ledger, and that the ledger's chain is whole.

With `--local DATA`, a single-machine rapd3's folder, the result can be named by its
id or its job's id, and its documents, ledger, results location and received files
are read from that folder.

Anything it cannot reach is reported as "not checked". It exits 0 when everything is
verified, 3 when it is only partly verified, and 1 when a check fails. A matching hash
shows that a result is unchanged, not that it is right.
