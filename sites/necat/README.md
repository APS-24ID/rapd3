# rapd3-necat

NE-CAT's site package: the sender, the Authenticator adapter, the copier and a reference consumer.

Part of [rapd3](https://github.com/APS-24ID/rapd3). The copier and the reference consumer are not written yet.

## `rapd3-necat sender`

This began as item M0(c) of the [phase 1 plan](../../docs/research/rapd3-phase1-plan.md). It follows the beamline's Redis streams under its own consumer group. For each entry it logs what arrived and the `signal.dataset` it gives ([signalling design](../../docs/research/rapd3-redis-signalling.md), sections 1 and 3). With a `[rapd3]` section in the site file it also sends each signal to rapd3's Redis (decision 39, as amended); without one it sends nothing.

```bash
rapd3-necat sender follow --site sender.toml
rapd3-necat sender check --site sender.toml --since 2026-12-12T00:00
```

- **Site file.** [`examples/sender.toml`](examples/sender.toml) shows every setting, with placeholders. NE-CAT's real file stays out of this repository (ADR 0012). The beamline's event format is still being built, so its field and state names are set in the file, not in the code. When the format changes, only the file changes.
- **One collection, several entries.** At NE-CAT the controls add an entry each time a collection's status changes, and only the first (`requested`) says where it is written. The sender joins a collection's entries by record id and builds the `success` signal from all of them. The master file's path can be made from other values with a template. A failure before `running` is logged as `withdrawn`, not `aborted`. At start-up the sender reads the last two days of its log, so a restart mid-collection loses nothing.
- **What it changes on the beamline's Redis.** It touches only its own consumer group. It creates that group once per stream, reads with `XREADGROUP` and acknowledges with `XACK`. It never makes a stream: it waits for a missing one. Other groups, such as RAPD 2's, keep their positions and pending entries.
- **Nothing lost.** A line is written to the log and synced before its entry is acknowledged. After a restart the sender first re-reads its own unacknowledged entries. A stream that appears while the sender runs is read from its first entry. A new group otherwise starts at new entries, or at everything the stream holds with `start = "all"`.
- **The log.** One JSON line per entry, one file per UTC day. Each line holds the raw fields and either the signal it would send or why it would send none (an unmapped state, a payload it cannot read). It also lists anything missing from that signal, such as no modification time.
- **Redis Sentinel.** With `sentinels` and `service` in place of `url`, the sender asks the sentinels for the master and reads from it. On a failover it reconnects through them and re-reads its pending entries. Replication is asynchronous, so the new master may deliver entries again; one already logged is logged again marked `redelivered` and changes nothing the sender remembers. Entries the controls wrote that never reached the new master show in `check` as logged but no longer in the stream.
- **`check`.** Reads the streams with `XRANGE` and `XINFO` only, so it changes nothing. For a time window it lists entries the stream holds that are not in the log, and shows every consumer group on each stream with its pending count and lag. It counts the signals by kind and state, which shows whether the stream says what is coming next (`anticipated`). It exits 1 if anything is missing.
- **Sending.** With `[rapd3]` (`url`, `site`, `username`, `password_file`, `sentinel_password_file`, and for TLS `ca`, `cert` and `key`), each signal is added to rapd3's `signals` stream before its entry is logged and acknowledged, under a message id made from the stream and entry id. If rapd3's Redis is away, the entry stays unacknowledged and is read and sent again once it is back; the hub drops a signal it already has. The log line records the id the signal was given (`sent`). The `url` is one server or, through Sentinel, `redis+sentinel://S1,S2,S3/MASTER/0` (`rediss` for TLS); the sender then follows the master through a failover as the hub does. The sender's Redis user may add signals and nothing else; `rapd3 redis --site SITE --sender USER` prints the line an administrator runs on every server. Signals the hub cannot act on, such as a kind the site file does not map, are recorded at the hub with the reason.
- **Credentials.** `password_file` names a file of mode 600 in `~/.config/rapd3/`. The sender refuses a file others can read.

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
- **Changing** is through the Authenticator's HTTP interface only, so its own checks apply and its refusals reach the person who asked. A change waits while the Authenticator is away.
- **What it takes care of.** The Authenticator leaves some things to whoever calls it: a sample changed without its project would move to the group's DEFAULT project; a sample moved to another puck stays on the old puck's list; a removed member stays the PI or contact. The connector sees to each. A puck filled again becomes a new puck, and a value someone changed in the Authenticator meanwhile is not overwritten.
- **What cannot be asked for from rapd3:** making or changing a session, deleting a project, a group or a user, and a second PI or contact.
- **Group admins** need an Authenticator with `PUT /groups/:id/admins/:user_id`. With an older one, asking for that role is refused with the reason, and the rest works.

The tests use a stand-in for the Authenticator. To run them against its own code, start it on an empty database whose name has `test` in it, and set `RAPD3_TEST_AUTHENTICATOR="URL KEY MONGODB_ADDRESS DATABASE"`. **The tests empty that database.**
