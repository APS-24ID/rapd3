# Writing a connector

rapd3 needs to know who people are, which groups they are in, and which sessions,
projects and samples a group has. At most sites those records already live in another
system. A **connector** is a separate program that joins the two: it sends the records
to rapd3, and carries the changes people make in rapd3 back to the system. rapd3 knows
nothing of the system itself, so a site writes its own connector, in any language that
speaks HTTP and JSON. A site with no such system needs none: its records then live in
rapd3.

The decision behind this is [ADR 0021](adr/0021-a-connector-stands-between-rapd3-and-the-home-of-its-records.md).
A complete small one, whose system is a folder of JSON files, is
[folder_connector.py](../packages/rapd3/examples/folder_connector.py).

## Words

- **Home**: the system a kind of record lives in. Each kind has one home.
- **Kind**: `user`, `group`, `membership` (a user in a group, and their roles),
  `session`, `project` or `sample`. A connector serves those its system has.
- **Source id**: the home's own id for a record: any text.
- **Change request**: something a person asked for in rapd3 that the home has not yet
  accepted or refused.

## Starting

Staff give a connector a name and a token:

```
rapd3 connector add mysystem --token-file ~/.config/rapd3/mysystem.token
```

Every request carries it as `Authorization: Bearer <token>`. All addresses below begin
with `/api/v1/connector`.

1. `GET` on that address itself gives your name, the `interface` version (now 1), and for each kind
   a JSON Schema of its fields.
2. `PUT /description` says what your system keeps. Send it at every start, first.
3. `PUT /records/{kind}/{source_id}` for every record you have, or, when there are many,
   `PUT /records/{kind}` with up to 1,000 at once: `{"records": {"<source id>": {...}}}`.
   It answers with those it `refused` and why, and takes the rest.
4. `POST /records/{kind}/compare` with the `source_ids` of all of them, so that rapd3
   retires what went while the connector was not running.
5. From then on, two things side by side: send what changes in your system (step 3, or
   `DELETE /records/{kind}/{source_id}` for what is gone), and carry out what
   `GET /changes` gives.

## The description

```json
{
  "said": "Our user office",
  "kinds": {
    "group": {"fields": {"group_name": {"change": false}, "institution": {}}},
    "sample": {
      "make": true,
      "retire": true,
      "fields": {
        "group_id": {"required": true, "change": false},
        "sample_name": {
          "required": true,
          "pattern": "[A-Za-z0-9_]+",
          "said": "letters, digits and _ only",
          "most": 40
        },
        "puck_pos": {"choices": ["1", "2", "3"]}
      }
    }
  }
}
```

`said` is your system's name for people. Per kind, `make` and `retire` say whether new
ones may be asked for and whether they may be retired or brought back (both no, if left out). `fields`
are those your system keeps. **A field you do not list is rapd3's own**: people change
it freely and you never see it. So a system that keeps little about a project loses
nothing: rapd3 keeps the rest.

A field's rules are checked before anyone is told their change was sent: `change` (may
it be changed; yes if left out), `required`, `pattern` (the whole value must match),
`choices`, `most` (the longest text, or the most in a list), and `said`, the pattern in words.

## Records

`PUT /records/{kind}/{source_id}` with `{"values": {...}}`: all the fields you keep, as
they now are; one left out has no value. Links (`group_id`, `project_id`, `user_id`, `support_id`, `session_ids`) are your own
source ids. Order does not matter: a link to a record not yet sent is accepted. The same
record again changes nothing, so when in doubt, send it. A value rapd3 cannot take is
refused with 422 and says why; report it, and go on with the others.

An empty `compare` is refused with 409 if rapd3 has any of the kind, since it is more
likely a failed read than an empty system.

Records are retired in rapd3, never deleted.

## Changes

`GET /changes?wait=30` gives what is waiting, oldest first, or waits up to that many
seconds (at most 60) for something:

```json
{"changes": [{
  "change_id": "6b2b…",
  "kind": "sample",
  "action": "make",
  "source_id": "6b2c…",
  "values": {"group_id": "…", "sample_name": "a_1"},
  "was": {},
  "by": {"kind": "person", "id": "…"},
  "at": "2026-12-23T10:00:00.000+00:00"
}]}
```

| `action` | What to do |
| --- | --- |
| `make` | Make it. `source_id` is an id for it, a 24-digit hexadecimal one as MongoDB's: use it if you can |
| `change` | Set `values`, and leave its other fields alone. `was` is what the person saw |
| `retire` | Take it out of use |
| `restore` | Bring it back, with `values` if given |
| `fetch` | Nobody asked: a dataset names this record and rapd3 lacks it. Answer with its `values` |

Then `POST /changes/{change_id}/answer`:

- `{"accepted": true, "source_id": "…", "values": {…}}`. `source_id` only if your system
  gave the record an id of its own. `values` is the record as it now is, if your system
  changed anything on the way, such as putting a name in capitals.
- `{"accepted": false, "reason": "There is already a project of this name"}`. The person
  reads the reason, so write it for them.

Four things matter most:

- **An answer whose `values` rapd3 cannot take is refused with 422.** Answer again
  without `values`: the change then counts as done just as asked. A `fetch` needs its
  `values`, so refuse that one with a reason instead. Do not send the same answer for
  ever, since later changes would wait behind it.
- **A change may be given twice.** It is given again until it is answered, and an answer
  can be lost. Before making a record, look whether you made it already.
- **Go in order.** A new sample follows its new project. If you refuse the project,
  rapd3 refuses the sample for you.
- **Refuse rather than guess.** If the record has changed in your system so that the
  change no longer makes sense, say so. If your system cannot be reached, do not answer:
  the change waits.

## People

rapd3 decides who may ask for what: staff, anything; a group's members, its
projects and samples; its admins (the role `admin` of a membership), also who is in it and
a few of its details; and everyone, their own name. These limits are not yet applied to
people who sign in: until they are, everyone the hub lets in counts as staff. A change that arrives has passed that. A membership's
`roles` are any of `member`, `pi`, `contact` and `admin`; if your system does not know
admins, leave them out of what you send and refuse them with a reason, or keep them in
the connector.

A new user arrives with a name, an email and a status, without a password, which rapd3
never sees.

## Trying one out

```
rapd3 connector check --token-file /tmp/check.token
```

plays rapd3 to a connector started on its address (`http://127.0.0.1:8739`) with that
token. It needs no database. It makes, changes and retires a project and a sample, asks
twice where an answer could be lost, and says what is right and wrong. **Join the
connector to a test copy of your system for this**, never to the one in use.

`rapd3 connector list` shows when each connector was last heard and how many changes
wait for it. `rapd3 connector remove NAME` ends its token and refuses what waits; the
records stay.
