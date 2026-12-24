# rapd3: records of people and samples

What NE-CAT's three systems keep about groups, sessions, projects and samples today, and a plan for rapd3's own records of them. This expands section 3.1 and milestone M2 of the phase 1 plan (`rapd3-phase1-plan.md`).

Written 2026-11-29. Read from the source code at these commits, all on `main`:

| System | Repository | Commit | What it is here |
|---|---|---|---|
| Authenticator | `remote/authenticator` | `b1f86f49` | Owns these records and their schemas |
| remote2 | `remote/remote-as` | `e60b05fd` | remote's backend, which shows them to users |
| RAPD 2 | `rapd/rapd` | `2433c6d5` | Processing, and its UI backend |

Paths below are relative to each repository. Section 2.8 adds what the records actually hold, read from a copy of the production `remote` database dated 2026-11-11 (on the maintainer's laptop as `remote_20261111`; 392 groups, 7,433 sessions, 721 projects, 310 samples, 75 pucks, 1,889 users). The laptop has no usable copy of RAPD 2's production database, so the checks that need it are in section 5, to be run on production.

---

## 1. Summary

1. **One database, three systems.** The records all live in the `remote` MongoDB database. The Authenticator owns them and is the only system with a schema for every kind. remote2 creates and edits groups, projects and users through the Authenticator's HTTP interface (`src/events/events.groups.ts:24`, `src/events/events.projects.ts:26`), but reads sessions and samples straight from the database with copies of the schemas (`src/events/events.module.ts:48-58`). RAPD 2 reads groups and sessions straight from the database (`src/database/mongodb_adapter.py:229`, `:267`) and its UI backend writes into the Authenticator's projects (`ui/backends/backend/src/results/results.service.ts:1619`).
2. **The copies have drifted.** There are five schema copies of these four kinds outside the Authenticator, and none matches it (section 3). Sample status is `CREATED` in the Authenticator and `created` in remote2's copy; remote2's session copy has no `session_number` or `status`; RAPD 2's project copy lacks a dozen fields.
3. **Links are kept at both ends.** A group lists its sessions, projects and users, and each of those names its group. A project lists its samples, and each sample names its project. Nothing keeps the two ends in step except the code that happens to write both.
4. **Names are copied everywhere.** `group_name` sits on sessions, projects, samples, pucks and dewars; `project_name` on samples; `group_names` on users. A rename updates only the records the renaming code remembers.
5. **Results are linked from the wrong side.** Projects and samples hold `result_ids`, and RAPD 2 adds to `project.result_ids` directly in the database. That is a write by one system into another's records, and it is invisible to the Authenticator's own change reporting, which sees only writes made through the Authenticator (`src/dashboard/dashboard-changes.ts`).
6. **Sessions are found by a number in a path.** At NE-CAT, RAPD 2 finds a run's session by taking the number at the end of the data directory and looking up `session_number` (`src/database/mongodb_adapter.py:301`, called from `src/sites/monitors/run_monitors/24-ID-E.py:229`). An older path still creates a differently shaped session in the `rapd` database (`mongodb_adapter.py:348`), and RAPD 2 sets `last_process` on sessions in the `rapd` database (`:927`, `:1233`), where NE-CAT's sessions do not live.
7. **The data are thinner than the schemas.** No project holds a model, sequence or cell; several fields are never set; statuses come in two spellings; and the lists that mirror a child's link are incomplete or unused (section 2.8).
8. **A project mixes three things:** what is known about the target (sequence, models, cell, ligand), how to collect it (aperture, distance, exposure, oscillation, transmission), and whether to process it (`processingToggle`, `structureSolutionToggle`).

The plan in section 4 keeps the Authenticator's field names, as decided, but stores each link once, stores ids rather than names, gives each kind one status vocabulary, and copies only the fields rapd3 uses.

---

## 2. The records today

### 2.1 Who reads and writes what

| Kind | Authenticator | remote2 | RAPD 2 processing | RAPD 2 UI backend |
|---|---|---|---|---|
| User | owns; schema | via Authenticator HTTP | reads (sign-in, authz) | schema copy |
| Group | owns; schema | via Authenticator HTTP | reads database directly | reads |
| Session | owns; schema | reads database; schema copy | reads database directly | two schema copies |
| Project | owns; schema | via Authenticator HTTP | carries `project_ids` on results | schema copy; **writes** `result_ids` |
| Sample | owns; schema | reads database; schema copy | sample id arrives with a run | — |
| Puck, dewar | owns; schema | reads for the load plan | puck id arrives with a run | — |

### 2.2 Group (`src/groups/schemas/group.schema.ts`)

| Field | Type | Note |
|---|---|---|
| `group_name` | string, required | display name |
| `short_name`, `institution`, `inst_short` | string | |
| `status` | `ACTIVE`, `INACTIVE`, `DELETED` | soft deletion |
| `pi_id`, `pi_name`, `contact_id`, `contact_name`, `creator_id` | user id and copied name | |
| `user_ids` | user ids | members; users also hold `group_ids` |
| `session_ids`, `project_ids`, `upload_ids` | ids | other end of `group_id` on each |
| `dewar_names`, `puck_names` | strings | |
| `posix_name`, `gid_number` | unique, immutable | file-system group |
| `last_login` | date | |

### 2.3 Session (`src/sessions/schemas/session.schema.ts`)

| Field | Type | Note |
|---|---|---|
| `session_number` | number, unique | the number in the data directory name |
| `beamline` | string | |
| `start_time`, `end_time` | dates | |
| `group_id`, `group_name` | id and copied name | |
| `status` | free string, default `CREATED` | no enum |
| `proprietary` | boolean | |
| `filespace` | string | where the data are written |
| `support_id`, `support_name`, `creator_id` | user ids and copied name | |
| `request_id` | string, unique, immutable | id from the scheduling system |

### 2.4 Project (`src/projects/schemas/project.schema.ts`)

| Group of fields | Fields |
|---|---|
| Identity | `project_name` (required), `group_id`, `group_name`, `creator_id`, `status` (`CREATED`, `DELETED`), `comments`, `project_priority` |
| The target | `protein_seq` (list), `pdbs` (list of codes), `ligand`, `element`, `spacegroup`, `unit_cell` {a, b, c, alpha, beta, gamma}, `min_res`, `required_res` |
| How to solve | `collection_type` (`NATIVE`, `SAD`, `MAD`, `SERIAL`), `structure_solution_type` (`MR`, `SAD`, `MAD`) |
| How to collect | `aperture`, `det_dist`, `exp_time`, `osc_start`, `osc_range`, `osc_width`, `transmission`, `collection_energy`, `collection_strategy` |
| Whether to process | `processingToggle`, `structureSolutionToggle` (both default true) |
| Links | `session_ids`, `sample_ids`, `result_ids`, `upload_ids`; `sha1` |

### 2.5 Sample (`src/samples/schemas/sample.schema.ts`)

| Field | Type | Note |
|---|---|---|
| `sample_name` | string, required | |
| `group_id`, `group_name` | id and copied name | |
| `project_id`, `project_name` | id and copied name | |
| `puck_id`, `puck_name`, `puck_pos` | id, copied name, position | the puck also maps position to sample (`src/pucks/schemas/puck.schema.ts:51`) |
| `status` | `CREATED`, `LOADED`, `QUEUED`, `SKIPPED`, `SCREENED`, `COLLECTED`, `DELETED` | with `status_history` |
| `current` | boolean | |
| `session_ids`, `result_ids`, `user_ids` | ids | |
| `conditions`, `comments` (list), `experiment_mode`, `sample_priority` | | |

### 2.6 How the copies differ from the Authenticator

| Copy | Differences |
|---|---|
| remote2 session (`src/shared/schemas/session.schema.ts`) | No `session_number`, `status`, `proprietary`, `request_id`. Adds `chat_messages`. Uses `created` and `modified` where the Authenticator has `createdAt` and `updatedAt`. |
| remote2 sample (`src/shared/schemas/sample.schema.ts`) | `status` defaults to lower-case `created`. Adds `mount_status` and `collect_status` (default `naive`) and `history` in place of `status_history`. `current` defaults to the string `'true'`. |
| RAPD 2 session (`ui/backends/backend/src/sessions/schemas/session.schema.ts`) | `status` defaults to lower-case `created`; every field required; no `request_id`. |
| RAPD 2 shared session (`ui/backends/backend/src/shared/schemas/session.schema.ts`) | As the Authenticator's, less `request_id`. |
| RAPD 2 project (`ui/backends/backend/src/projects/schemas/project.schema.ts`) | Lacks `aperture`, `det_dist`, `exp_time`, the three oscillation fields, `transmission`, both toggles, `project_priority`, `sha1` and `upload_ids`. `status` lower-case `created`. `unit_cell` untyped. |

### 2.7 How a run finds its records

At 24-ID-E a run arrives with `session_id`, `sample_id`, `puck_id` and the mounter position (`src/control/controller.py:455-480` shows one; `src/sites/monitors/run_monitors/24-ID-E.py:66-69` casts them). RAPD 2 then replaces the session id with the one it finds from the directory name (`24-ID-E.py:372`). The ids the beamline sends are the Authenticator's.

### 2.8 What the records actually hold

Every top-level field of every document was counted with its types, and the values of each status and choice field were tallied. Ids beginning `de3000…` on nine samples are hand-made, not generated.

**Fields the schemas have that the data never or barely use**

| Field | Present | Note |
|---|---|---|
| `session.request_id` | 0 of 7,433 | Never set |
| `session.proprietary` | 7,433, all `false` | Never used |
| `session.status` | all `created` (lower case) | The schema's default is `CREATED`; no session has moved on |
| `project.pdbs`, `protein_seq`, `spacegroup`, `unit_cell` | 5 projects, all placeholders | `pdbs: ['']`, empty strings, a cell of zeros. **No project holds a model, a sequence or a cell.** |
| `project.ligand`, `element` | 721, all `none` or empty | |
| `project.min_res`, `required_res` | 5, all `null` | |
| `project.collection_type`, `structure_solution_type`, `collection_strategy` | 13 | Values `Native` (12) and `Anomalous` (1); the schema's enum is `NATIVE`, `SAD`, `MAD`, `SERIAL` |
| `project.processingToggle`, `structureSolutionToggle` | 721, all `true` | Never switched off |
| `project.upload_ids` | 405, all empty | |
| `sample.conditions` | 0 | Never set |
| `sample.comments`, `user_ids`, `result_ids` | 301 each, all empty | |
| `sample.project_name` | 1 of 301 | The copy is not kept |
| `sample.puck_name` | 44 of 307 | The puck's name has to come from the puck |
| `group.creator_id`, `posix_name`, `gid_number` | 2 | POSIX fields are new and almost unused |

**Fields and values the data have that the schemas do not**

| What | Where | Note |
|---|---|---|
| `role` | 1,887 users: `user` 889, `site_admin` 14, null 986 | Commented out of the Authenticator's schema (`src/users/schemas/user.schema.ts:75`) but used by remote2 (`src/events/events.gateway.ts:947`) |
| `login_delay_until` | 1 user | |
| `status_rank` | 96 samples | Left over from an Authenticator change since removed (commit `cd80302a`) |
| `chat_messages`, `created`, `modified` | 1 session | Written by remote2 with its own schema copy |
| Sample status `queued` (lower case) | 32 samples, all written 2026-01-14 | Not in the enum, which has `QUEUED` |
| Project status `created` (lower case) | 430 projects (all made in 2025), beside 291 `CREATED` (2026) | Two spellings of one state |
| Sample `current` against status | 18 `DELETED` but current; 16 `LOADED` but not current | The two fields disagree |
| Nine samples with only a name, puck and position | ids `de3000020…` | No group, project or status |

**Links**

| Link | Child side | Parent side | Agreement |
|---|---|---|---|
| Session → group | 7,433 | `group.session_ids`: 18 | The parent list is effectively unused, and 17 of its 18 ids point at no session |
| Project → group | 721 | `group.project_ids`: 623 | 99 projects missing from their group's list; 1 listed id points at no project |
| Sample → project | 298 | `project.sample_ids`: 165 | 133 samples missing from their project's list |
| User ↔ group | 1,904 | 1,904 | Agree exactly |
| Sample → puck position | 307 | puck map: 280 | Agree; 5 samples name a puck that does not exist; one puck position holds two current samples |

37 sessions and 10 projects belong to groups that no longer exist (two groups, removed outright rather than marked `DELETED`). 36 sample-to-session links point at two sessions that do not exist.

**Names and numbers**

- `session_number` is unique, from 7 to 7,751.
- Group names are not unique: 6 names and 17 short names are shared by more than one group. Nothing can match a group by name.
- Copied names mostly agree with their source: 2 of 711 project `group_name`s and 3 of 288 `pi_name`s differ.
- Beamlines are `E` (4,036) and `C` (3,395), with one `T` and one `None`.

**Spanning sessions.** 18 samples list more than one session. No project lists more than one, and only 38 list any, so the Authenticator records little about which sessions a project spans; rapd3 learns it from datasets.

---

## 3. What this means for rapd3

- **Ids (decided 2026-11-29).** A record fed from the Authenticator keeps the Authenticator's id as its rapd3 record id (ADR 0001, as amended). The beamline already sends those ids with each run and remote already uses them.
- **The reference model has no source at NE-CAT today.** No project in the Authenticator holds a model, a sequence or a cell (section 2.8). The DIMPLE chain in phase 1 needs one, so in M2 and M3 the model comes from a project file attached in rapd3, or is named with the job. Filling projects in the Authenticator is a matter for its users and its forms, not for rapd3.
- **Placeholders mean "not given".** `none`, empty strings, `['']` and a cell of zeros are read as absent.
- **One end of each link.** Two-ended links drift because two writes must both happen. rapd3 stores the link on the child (session → group, project → group, sample → project) and answers the reverse question by query.
- **Ids, not names.** rapd3 stores no copied names in its working store. The shared record may carry names for readers' convenience, filled when the record is written and rewritten when the named record changes; they are copies and say so in the published shape.
- **Results point at what they are about.** A result names its dataset, and the dataset names its session and sample. Nothing in rapd3 adds result ids to a project or sample, and rapd3 never writes to the Authenticator's records. remote, which may read `project.result_ids` today, would find a project's results in the shared record by project id instead.
- **Two meanings of "a sample's sessions".** The Authenticator's `session_ids` on a sample or project are the sessions it was planned or shipped for. The sessions in which it was actually collected follow from its datasets. rapd3 keeps the first as fed and derives the second.
- **One status vocabulary per kind,** in upper case, with history coming from rapd3's record of every change rather than a `status_history` field.
- **Collection settings are not rapd3's.** The "how to collect" fields belong to the collection software. rapd3 does not copy them in phase 1. *Amended 2026-12-23:* except `collection_strategy` and `collection_energy`, which the sample sheet carries, so that a sheet entered in rapd3 is kept whole. It does copy the two toggles, because they say whether rapd3 should process and solve.

---

## 4. Plan

### 4.1 The records, version 1

Field names are the Authenticator's (decision 8). Every record also carries the fields from ADR 0001 (`kind`, `record_version`, its id) and, for fed records, `source` and `source_id` and the time of the last feed.

| Kind | Fields | Left out, and why |
|---|---|---|
| User | `user_name`, `short_name`, `email`, `staff`, `status`, sign-in subject | `role`: in the data but not the Authenticator's schema, and rapd3 decides access from `staff` and membership. Passwords, phone, SMS, `login_attempts`: rapd3 stores no credentials. `group_ids`, `group_names`: membership is its own record. POSIX ids: not used in phase 1. |
| Membership | `user_id`, `group_id`, `roles` (`member`, `pi`, `contact`) | Replaces `group.user_ids`, `user.group_ids`, `pi_id` and `contact_id`. |
| Group | `group_name`, `short_name`, `institution`, `inst_short`, `status` | All id lists (derived); `dewar_names`, `puck_names`, `upload_ids` (shipping stays with NE-CAT); `posix_name`, `gid_number` (not used in phase 1, but see section 6); `last_login`. |
| Session | `session_number`, `beamline`, `start_time`, `end_time`, `group_id`, `status`, `proprietary`, `filespace`, `support_id` | `group_name`, `support_name` (copies). `request_id` (never set). `chat_messages` is remote2's. `status` and `proprietary` are kept although no session uses them yet. |
| Project | `project_name`, `group_id`, `status`, `comments`, `project_priority`, `protein_seq`, `pdbs`, `ligand`, `element`, `spacegroup`, `unit_cell`, `min_res`, `required_res`, `collection_type`, `structure_solution_type`, `collection_strategy`, `collection_energy`, `processingToggle`, `structureSolutionToggle`, `session_ids` | The other "how to collect" fields; `sample_ids`, `result_ids`, `upload_ids` (derived or replaced by project files); `sha1`. |
| Project file | `project_id`, `name`, `kind` (model, sequence, other), `sha256`, where it is stored | New: the reference model DIMPLE needs. |
| Sample | `sample_name`, `project_id`, `group_id`, `puck_name`, `puck_pos`, `status`, `current`, `conditions`, `comments`, `experiment_mode`, `sample_priority`, `session_ids`, and rapd3's two additions: `ligand` and `group_label` (decision 9) | `project_name`, `group_name` (copies); `result_ids` (derived); `puck_id` (pucks stay with NE-CAT; kept only as a source reference if sent); `status_history`, `status_rank`; `user_ids`. The adapter fills `puck_name` from the puck, since only 44 of 307 samples carry it. |
| Crystal | `sample_id`, `label` | As in the design note, section 5.9. |

`group_id` stays on the sample as well as on its project because a sample can exist before it is placed in a project, and access is decided by group.

*As built (2026-12-22, `rapd3.hub.people` and `rapd3.hub.records`):* the six kinds above other than project files, which were there already, and crystals, which wait for a signal that names one. Four things differ from the table. A membership has `roles`, a list, since one person can be both PI and contact. A record's history is a `Change` for each change, with the values before and after; its event names only the fields, because the event log is read more widely. A record made here cannot move to another group. The time of the last feed is not kept: a feed that sends the same again writes nothing. Users and memberships have no HTTP address, and access by group is not enforced, until sign-in is on. *2026-12-23:* users and memberships have addresses, and the rules for groups are written, but only the development view applies them.

### 4.2 The NE-CAT feed

*Decided 2026-12-03 (ADR 0009); this section replaces the earlier plan to read the Authenticator's HTTP interface on a timer. Checked against the Authenticator at `954266c2`.* The HTTP interface has no "changed since" query and one shared key with no scopes, and its query routes pass the request body to MongoDB unchecked (filed as `remote/authenticator#56`). The Authenticator's own change reporting stays inside its process.

- **Direct read.** The adapter in `rapd3-necat` reads the `remote` database with its own read-only user. `rapd3-necat` depends on `pymongo`; the core does not.
- **Change streams** on `users`, `groups`, `sessions`, `projects`, `samples` and `pucks` bring each change as it happens, including writes that do not go through the Authenticator. Their resume tokens are kept in the hub's store. *Changed 2026-12-23:* none are kept (below).
- **A full comparison** runs at start-up, whenever a resume token has expired from the oplog, and nightly. It upserts what differs and catches anything a stream missed.
- **Deletes.** Users, sessions, projects and pucks are deleted outright in the Authenticator; groups and samples are marked. A delete on a stream, or a record missing from a full comparison, retires rapd3's copy. It is never erased.
- **The database user.** A custom role, `rapd3_feed`, grants `find` and `changeStream` on those six collections and nothing else: not `deleted_users`, `dewars`, `uploads` or the rest. The password hash is stripped by the server: every read of `users` projects out `pass` and `pass_history`, and the `users` change stream has a `$project` stage that removes them from `fullDocument` and `updateDescription`. A test in `rapd3-necat` fails if any read of `users` lacks the stripping. The credential lives in `~/.config/rapd3/`, mode 600. Moving the hashes into a collection the role cannot read is filed as `remote/authenticator#57`; rapd3 does not wait for it.
- **Memberships** exist only where both `users.group_ids` and `groups.user_ids` list the pair, so a half-written membership grants nothing. A change on either side re-reads both documents. A pair on one side only is listed for staff, never guessed; the 2026-11-11 copy has 1,904 pairs on each side and none on one side only. `pi_id` and `contact_id` become the roles `pi` and `contact`, and a `pi_id` who is not a member is listed for staff. `primary_group_id` sets only the default view. Access to a session comes from its `group_id`; `creator_id` and `support_id` are information only.
- **Pucks** are read only to fill each sample's `puck_name` and follow a puck's rename; they are not rapd3 records (phase 1 plan 8.1). A sample naming a puck that does not exist keeps `puck_pos` with no name, and a puck position holding two current samples is listed for staff.
- **Read only.** rapd3 writes nothing to the Authenticator. remote finds rapd3's results for a project or sample in the shared record by `project_id` or `sample_id`. Records made in rapd3 stay in rapd3; an exporter in `rapd3-necat` is possible later if NE-CAT asks. *To change (2026-12-23):* a connector will carry changes made in rapd3 to the Authenticator, through its HTTP interface (ADR 0021). *Built 2026-12-23:* `rapd3-necat connector`, described in `sites/necat/README.md`. No resume tokens are kept; everything is compared at each start.
- It maps each record to version 1: drops the left-out fields, upper-cases statuses, turns memberships and `pi_id` and `contact_id` into membership records, and turns `request_id` into the session's source id.
- Statuses are upper-cased, so `created` and `queued` become `CREATED` and `QUEUED`. `collection_type` values outside the enum are kept upper-cased (`ANOMALOUS`) and reported, since the Authenticator's form and its enum disagree.
- Placeholders (`none`, `''`, `['']`, a cell of zeros) become absent values.
- Records are matched by id only, never by name: group names are not unique.
- A record whose group or project does not exist is kept, marked as missing its parent, and listed for staff. A sample with no group is not taken, since access depends on the group; the nine such samples today look like test records.
- Unknown statuses and fields are logged and skipped, never guessed.

**Sign-in** at NE-CAT goes through the Authenticator's own OIDC provider (its `oauth` branch), through rapd3's generic OIDC component; Auth0 stays possible by configuration (ADR 0010). The token's `sub` is the Authenticator's user id, which is the rapd3 user id because fed records keep their ids. rapd3 takes only identity from the token; groups and roles come from the fed records.

### 4.3 How a signal finds its records

The signal may carry a session id, a sample id and a crystal label. The hub uses what it is given. Finding a session from a directory name is NE-CAT's rule, so it lives in the NE-CAT sender, not the hub. If a signal names a sample or session the hub does not yet have, the hub places the dataset with the bare id and processing starts at once; it never waits for the feed. The hub asks the adapter for that id (`feed.fetch`, in `rapd3-redis-signalling.md`), and the adapter reads it directly and stores it as the stream would have. Until the session is known its group is unknown, so the dataset and its results are visible to staff only; when the record arrives, access follows with nothing rewritten. An id still missing after the fetch and the next full comparison is listed for staff, never filled with a placeholder. *Revised 2026-12-03;* before, the hub fetched the record before placing the dataset. *As built,* the hub gives the connector a `fetch` change request over HTTP.

### 4.4 In the shared record

Groups, sessions, projects, project files, samples and crystals are written to the shared record at version 1, with copied names (`group_name`, `project_name`) marked as copies. *Decided 2026-11-30:* users and memberships are written too, so that the shared record is the one copy that is backed up and the hub's store can be rebuilt from it (phase 1 plan, section 8.1). A user record holds only what sign-in and access need: id, email as the sign-in match, name, staff flag and status. Outside readers' database role leaves out the users and memberships collections unless a site grants them. *Before 2026-11-30* this section left users and memberships out, because remote and the Authenticator already hold people. *Replaced 2026-12-20 to 22 (ADRs 0015, 0016, 0019):* these records stay in rapd3's MongoDB database. The outlet's records carry ids only, and remote reads the dataset summaries.

### 4.5 Work, within M2

| Step | Done when |
|---|---|
| 1. Field use and values from production | Done for the `remote` database from the 2026-11-11 copy (section 2.8); the RAPD 2 checks in section 5 remain |
| 2. Write the version 1 definitions | One published definition per kind, with the mapping from the Authenticator beside it |
| 3. Records, create and edit, history, access by group in the hub | As in M2 |
| 4. NE-CAT adapter | Every group, session, project and sample in a copy of the `remote` database maps without loss of a kept field; a change made in the copy arrives through its change stream; no read of `users` returns a hash |
| 5. Signal placement | A run from 24-ID-E lands on the right session, sample and project |
| 6. Shared record writer for these kinds | An outside program with read-only access can show a project and its samples from the shared record (remote itself reads it from M6) |

Steps 1 to 4 fit within the 5 to 9 person-weeks the phase 1 plan gives M2. *Revised 2026-11-30:* steps 5 and 6 need the sender and the shared-record writer, which the plan builds in M4, so they are done and checked there.

---

## 5. Checks still to run on production

These need RAPD 2's production database, which the laptop does not have. Run read-only and paste back the output; it contains only counts and dates. Set the two database names first.

```js
// mongosh, connected read-only
const REMOTE = db.getSiblingDB("remote"), RAPD = db.getSiblingDB("rapd");   // set to production's names
const since = ObjectId.createFromTime(Date.parse("2026-01-01") / 1000);
const samples = new Set(REMOTE.samples.distinct("_id").map(String));
const sessions = new Set(REMOTE.sessions.distinct("_id").map(String));
let n = 0, withSample = 0, sampleFound = 0, sessionFound = 0, withProject = 0;
RAPD.runs.find({_id: {$gte: since}}, {sample_id: 1, session_id: 1, project_id: 1}).forEach(r => {
  n++;
  if (r.sample_id) { withSample++; if (samples.has(String(r.sample_id))) sampleFound++; }
  if (r.session_id && sessions.has(String(r.session_id))) sessionFound++;
  if (r.project_id) withProject++;
});
print("runs since 2026", n, "with sample_id", withSample, "found in samples", sampleFound,
      "session found", sessionFound, "with project_id", withProject);
let ids = 0, missing = 0;
REMOTE.projects.find({"result_ids.0": {$exists: true}}, {result_ids: 1}).forEach(p =>
  p.result_ids.forEach(id => { ids++; if (!RAPD.results.findOne({_id: id}, {_id: 1})) missing++; }));
print("project.result_ids", ids, "not in results", missing);
print("results with project_ids", RAPD.results.countDocuments({"project_ids.0": {$exists: true}}),
      "of", RAPD.results.estimatedDocumentCount());
print("projects with a model or sequence now",
      REMOTE.projects.countDocuments({$or: [{pdbs: {$elemMatch: {$nin: [""]}}}, {protein_seq: {$elemMatch: {$nin: [""]}}}]}));
```

They answer three things: whether runs' sample ids resolve, so the "same sample" rule can work; whether `project.result_ids` is complete enough that remote relies on it; and whether any project has gained a model since 2026-11-11.

---

## 6. Open questions

1. **POSIX group.** If rapd3 writes results into a group's file space it may need the group's `gid_number`. Recommendation: leave it out of phase 1, where results are written by the hub's own account.
2. ~~**Who stops RAPD 2 writing `project.result_ids`.**~~ *Decided 2026-12-03:* the shared record offers results of a project and of a sample from the start. remote reads rapd3's results there, RAPD 2's from `project.result_ids` while RAPD 2 runs, and from RAPD 2's frozen database after that; that is a remote change in M6 (ADR 0013). rapd3 never writes to the Authenticator. *Replaced 2026-12-22 (ADR 0019):* remote reads the dataset summaries.

**Who may change people and groups** *(maintainer, 2026-12-23: staff manage users and groups, and a group may have admins)*. As built in `rapd3.hub.members` and `access.py`:

| Who | May |
|---|---|
| Staff | Make, change and retire any user or group; set any role, the PI's too. Not take away their own staff access, nor retire themselves |
| A group's admins | Add someone by email, as a new user if rapd3 knows no one by it; remove members; make members admin or contact; correct the group's institution. Not the group's name or status, nor its PI. The only admin cannot leave or stop being one, except by staff |
| Everyone | See who is in their groups, but not others' emails; correct their own name |

A new user made by an admin is on probation (`PROBATION`) until staff make them active. A PI is not an admin unless made one. Where the hub does not know who asks, it answers nothing about people.

The design note's section 5.9 says rapd3 "never writes to the source" and stores corrections beside the copied values. The phase 1 plan's later decision (8.1, item 3) is that the feed keeps the fields it sends and rapd3 edits the rest. This document follows the later decision.
