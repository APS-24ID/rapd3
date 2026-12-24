# The NE-CAT feed reads the Authenticator's database directly

_Amended 2026-12-23 by ADR 0021: the adapter becomes part of NE-CAT's connector, which also asks the Authenticator for changes made in rapd3, through its HTTP interface only. Its access to the database stays read-only._

*Decided by the maintainer on 2026-12-03. Details in `docs/research/rapd3-people-and-samples.md` section 4.2. Settles item 2 of section 8.2 in `docs/research/rapd3-phase1-plan.md`.*

The NE-CAT adapter in `rapd3-necat` reads users, groups, sessions, projects, samples and pucks straight from the Authenticator's `remote` MongoDB database, not through the Authenticator's HTTP interface. It connects as a user whose custom role, `rapd3_feed`, grants `find` and `changeStream` on those six collections and nothing else. Change streams carry each change as it happens, with no resume tokens kept (amended 2026-12-23: a full comparison costs seconds, and the connector of ADR 0021 stays without state). A full comparison runs at every start-up, whenever a stream loses its place, and daily. A record deleted on a stream, or missing from a full comparison, is retired in rapd3, never erased.

The password hashes on `users` are removed by the server: every read projects them out, and the `users` change stream has a `$project` stage that removes them from the full document and the update description. A test in `rapd3-necat` fails if any read of `users` lacks the stripping. The adapter never writes to the Authenticator. `pymongo` is a dependency of `rapd3-necat` only.

## Why

The HTTP interface could not do the job safely. It has no way to ask for records changed since a time, so the adapter would have had to read everything on a timer. Its one key is shared by every client, has no scopes, and is also accepted in the query string. Its query routes pass the request body to MongoDB as an unchecked filter (`remote/authenticator#56`). Its change reporting stays inside its own process. A database role, by contrast, can be limited to reading six collections, and change streams report every write, including those made around the Authenticator, within moments.

## Considered Options

- **The Authenticator's HTTP interface on a timer.** The plan's earlier recommendation, so that rapd3 depended on no other system's database. Rejected for the reasons above: a full read every cycle, changes seen late, and a shared key that grants far more than reading.
- **Webhooks or a change feed added to the Authenticator.** Rejected for phase 1. It needs work in the Authenticator before rapd3 can start, and change streams already give the same thing.
- **Polling the database on `updatedAt`.** Rejected. It misses deletes, and the schemas' timestamps do not cover writes made around the Authenticator.

## Consequences

- rapd3 depends on the Authenticator's collection shapes. The adapter's mapping is tested against a copy of the `remote` database, unknown fields are logged and skipped, and the nightly comparison reports what it could not map.
- NE-CAT's database administrators create the role and user. The credential is kept in `~/.config/rapd3/`, mode 600.
- The hashes are kept out by rapd3's own code until `remote/authenticator#57` moves them into a collection the role cannot read. The test stays after that. Until then the role itself can read `users.pass`: the stripping is a projection the adapter asks for, not something the server enforces, and a view that hides the field cannot carry a change stream. Anyone holding the credential could read the hashes, which is recorded as a risk in the plan's section 9 (*amended 2026-12-06*).
- Change streams need a replica set; `remote` already runs as one (confirmed 2026-12-06). After any time away the connector runs a full comparison, so the oplog's window does not matter.
- remote finds rapd3's results by searching the shared record on project or sample id. rapd3 never adds `result_ids` to the Authenticator's records, as RAPD 2 does. _Amended 2026-12-22 (ADR 0019): remote matches a dataset summary by the detector's series id._
