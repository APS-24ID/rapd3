# rapd3-necat

NE-CAT's site package: the sender, the copier, and the connector to the Authenticator.

Part of [rapd3](https://github.com/APS-24ID/rapd3). A reference consumer is planned and not written yet. To run these as services, see [Running rapd3 as services](../../docs/deploy.md).

## `rapd3-necat sender`

This began as item M0(c) of the [phase 1 plan](../../docs/research/rapd3-phase1-plan.md). It follows the beamline's Redis streams under its own consumer group. For each entry it logs what arrived and the `signal.dataset` it gives ([signalling design](../../docs/research/rapd3-redis-signalling.md), sections 1 and 3). With a `[rapd3]` section in the site file it also sends each signal to rapd3's Redis (decision 39, as amended); without one it sends nothing.

```bash
rapd3-necat sender follow --site sender.toml
rapd3-necat sender check --site sender.toml --since 2026-12-12T00:00
```

- **Site file.** [`examples/sender.toml`](examples/sender.toml) shows the settings, with placeholders. NE-CAT's real file stays out of this repository (ADR 0012). The beamline's event format is still being built, so its field and state names are set in the file, not in the code. When the format changes, only the file changes.
- **One collection, several entries.** At NE-CAT the controls add an entry each time a collection's status changes, and only the first (`requested`) says where it is written. The sender joins a collection's entries by record id and builds the `success` signal from all of them. With `[files]` in the site file it holds that signal until the beamline says the files are written, for at most three minutes, and names the master file it is given ([ADR 0020](../../docs/adr/0020-a-collection-is-complete-when-its-files-are-written.md)); without that, the path can be made from other values with a template. Each point of a multipoint record is sent as a dataset of its own (`[series]`, [ADR 0017](../../docs/adr/0017-a-multipoint-record-is-one-dataset-per-point.md)). A failure before `running` is logged as `withdrawn`, not `aborted`. At start-up the sender reads the last two days of its log, so a restart mid-collection loses nothing.
- **What it changes on the beamline's Redis.** It touches only its own consumer group. It creates that group once per stream, reads with `XREADGROUP` and acknowledges with `XACK`. It never makes a stream: it waits for a missing one. Other groups, such as RAPD 2's, keep their positions and pending entries.
- **Nothing lost.** A line is written to the log and synced before its entry is acknowledged. After a restart the sender first re-reads its own unacknowledged entries. A stream that appears while the sender runs is read from its first entry. A new group otherwise starts at new entries, or at everything the stream holds with `start = "all"`. A group that is deleted, or lost in a failover, while the sender runs is made again just after the newest entry logged.
- **The log.** One JSON line per entry, one file per UTC day. Each line holds the raw fields and either the signal it would send or why it would send none (an unmapped state, a payload it cannot read). It also lists anything missing from that signal, such as no modification time. A signal held for its files is logged with what it waits for, and again when it is sent or given up.
- **Redis Sentinel.** With `sentinels` and `service` in place of `url`, the sender asks the sentinels for the master and reads from it. On a failover it reconnects through them and re-reads its pending entries. Replication is asynchronous, so the new master may deliver entries again; one already logged is logged again marked `redelivered` and changes nothing the sender remembers. Entries the controls wrote that never reached the new master show in `check` as logged but no longer in the stream.
- **`check`.** Reads the streams with `XRANGE` and `XINFO` only, so it changes nothing. For a time window it lists entries the stream holds that are not in the log, and shows every consumer group on each stream with its pending count and lag. It counts the signals by kind and state, which shows whether the stream says what is coming next (`anticipated`). It exits 1 if anything is missing.
- **Sending.** With `[rapd3]` (`url`, `site`, `username`, `password_file`, `sentinel_password_file`, and for TLS `ca`, `cert` and `key`), each signal is added to rapd3's `signals` stream before its entry is logged and acknowledged, under a message id made from the stream and entry id. If rapd3's Redis is away, the entry stays unacknowledged and is read and sent again once it is back; the hub drops a signal it already has. The log line records the id the signal was given (`sent`). The `url` is one server or, through Sentinel, `redis+sentinel://S1,S2,S3/MASTER/0` (`rediss` for TLS); the sender then follows the master through a failover as the hub does. A new master may lack the last signals the old one took, so when the master changes, or a connection to it was lost, the sender sends the signals of the last 10 minutes again, in order, and once more 15 s later. The sender's Redis user may add signals and nothing else; `rapd3 redis --site SITE --sender USER` prints the line an administrator runs on every server. The sender also sets a heartbeat, `sender:hb`, which the hub's Infrastructure page shows: the printed user may not, and is then shown as not heard from, unless it is given `(~rapd3:SITE:sender:hb +set)` too (Redis 7 or newer). Signals the hub cannot act on, such as a kind the site file does not map, are recorded at the hub with the reason.
- **Credentials.** `password_file` names a file of mode 600 in `~/.config/rapd3/`. The sender refuses a file others can read.

## `rapd3-necat copier`

The copier puts each finished result's files in the user's process directory, beside the data they came from ([phase 1 plan](../../docs/research/rapd3-phase1-plan.md), section 3.3). It follows rapd3's `events` stream under its own consumer group and fetches the files from the hub over HTTP. It is the only part of rapd3 that writes to users' file space. **It is switched off until the site file says `enabled = true`**, which at NE-CAT waits for M6.

```bash
rapd3-necat copier follow --site copier.toml --dry-run   # say what it would write
rapd3-necat copier follow --site copier.toml             # copy, if switched on
rapd3-necat copier status --site copier.toml             # what was copied, and what was not and why
rapd3-necat copier retry --site copier.toml [RESULT...]  # try results it refused or gave up again
```

[`examples/copier.toml`](examples/copier.toml) shows every setting, with placeholders.

- **Where.** The data's own path, with the results folder in place of the data folder, then a folder for the run, `rapd`, and one for the result: `LAB/SESSION/data/SAMPLE/RUN.nxs` gives `LAB/SESSION/process/SAMPLE/RUN/rapd/PIPELINE_YYYYMMDD-HHMMSS/`, with the time the job finished, in UTC. Each result has its own folder ([ADR 0022](../../docs/adr/0022-the-copier-gives-each-result-a-folder-of-its-own.md)), so processing again adds a folder and changes none. A result that supersedes another is added too, and names it.
- **What.** Every file of a result, with the run's name in front (`RUN_merged.mtz`), `SHA256SUMS` for `sha256sum -c`, and `rapd3.json`, which names the result, its record hash, its job and each file's role. Results that answer `reduce` or `fit-ligand` are copied, negative ones included: those have only their log. `questions` changes this.
- **Whole or not at all.** Files are written in a hidden folder, `.rapd3-RESULT.partial`, checked against their recorded size and sha256, and only then is the folder renamed. A name something else has is left alone, and the result's id is added to the copier's.
- **Only where it should.** A path with `..`, one outside the `data` pattern, or a symbolic link anywhere below the storage's root is refused. The copier never makes a session's results folder: if that is missing, the storage may not be mounted, so it waits.
- **Owner and modes.** Files belong to the account the copier runs as. Folders are 750 and files 640, and take their group from the folder they are in. The copier changes no owner or mode.
- **Nothing lost, nothing twice.** Each event is kept in the copier's state (`copier.db`) before it is acknowledged. Events the stream no longer holds are read from the hub's log. After a crash, a folder already in place is recognised by its `rapd3.json`. The first start begins at the hub's newest event and copies nothing older.
- **Trying again.** A result that cannot be copied is tried again after a minute, then less often, down to once an hour, for 30 days, while others go on. If the hub is away, everything waits for it. A result it refuses, such as one with a link on its path, is not tried again without `retry`. A storage that hangs, rather than failing, holds up the copier until it answers.
- **Dry run.** `--dry-run` works with the copier switched off. It goes through the results still on the stream (a week's), then follows new ones. It writes no file and no state, and does not touch the consumer group.

**What it needs.** A machine with the storage mounted writable; the account that owns the results folders; a local disk for its state; the hub's HTTP interface; and a Redis user of its own, made on every server. **With sign-in on, the hub has no lasting token for the copier yet:** the only key it takes is `hub.key` in its data folder, which changes each time the hub starts and which only the hub's user can read. `SITE` is the installation's name and `PASSWORD` a long random one. Redis before 7.2 refuses `+client|setinfo`: leave it out there.

```
ACL SETUSER rapd3-SITE-copier reset on resetchannels ~rapd3:SITE:events -@all +ping +hello +client|setname +client|setinfo +xgroup|create +xreadgroup +xack +xpending +xrange >PASSWORD
```

## `rapd3-necat connector`

At NE-CAT, users, groups, memberships, sessions, projects and samples live in the Authenticator. The connector ([ADR 0021](../../docs/adr/0021-a-connector-stands-between-rapd3-and-the-home-of-its-records.md)) brings them into rapd3 and carries back what people change there. To rapd3 it speaks only the published [connector interface](../../docs/connector.md).

```bash
rapd3-necat connector look --config connector.toml
rapd3-necat connector run --config connector.toml
```

- **Settings.** [`examples/connector.toml`](examples/connector.toml) shows them with placeholders. The token, the database's address and the API key are in files of mode 600, and the connector refuses a file others can read.
- **`look`** reads the Authenticator's database and counts what would be sent, and what would be left out and why. It sends nothing.
- **Reading only, to begin with.** Without `[authenticator]` in the settings, `run` sends records and changes nothing: rapd3 is told that they are changed in the Authenticator. Adding the section allows changes.
- **Reading** is from the database, as a user that can only read (ADR 0009). Everything is compared at each start, once a day, and when a change stream loses its place, so no place is kept between runs. Password hashes are left out by the server in every read, and a change stream says only which document changed.
- **Only some of it.** `[only]` in the settings keeps the sessions of some beamlines, or from a date on, with their groups and those groups' projects and samples, and leaves people out if told to. A new session that brings in another group brings its projects and samples too. `look` counts what is left.
- **Changing** is through the Authenticator's HTTP interface only, so its own checks apply and its refusals reach the person who asked. A change waits while the Authenticator is away.
- **What it takes care of.** The Authenticator leaves some things to whoever calls it: a sample changed without its project would move to the group's DEFAULT project; a sample moved to another puck stays on the old puck's list; a removed member stays the PI or contact. The connector sees to each. A puck filled again becomes a new puck, and a value someone changed in the Authenticator meanwhile is not overwritten.
- **What cannot be asked for from rapd3:** making or changing a session, deleting a project, a group or a user, bringing back a deleted sample, changing a project's or a sample's status, and a second PI or contact.
- **Group admins** need an Authenticator with `PUT /groups/:id/admins/:user_id`. With an older one, asking for that role is refused with the reason, and the rest works.

The tests use a stand-in for the Authenticator. To run them against its own code, start it on an empty database whose name has `test` in it, and set `RAPD3_TEST_AUTHENTICATOR="URL KEY MONGODB_ADDRESS DATABASE"`. **The tests empty that database.**
