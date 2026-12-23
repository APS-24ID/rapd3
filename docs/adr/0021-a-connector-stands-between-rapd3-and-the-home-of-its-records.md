# A connector stands between rapd3 and the home of its records

*Decided by the maintainer on 2026-12-23. Details in `docs/research/rapd3-sample-sheet.md` section 6.8. Built 2026-12-23; the interface is described in `docs/connector.md`.*

Every kind of record of people and samples has one home, the system where it is made and changed. Where a site has no other system, that is rapd3. At NE-CAT, users, groups, sessions, projects and samples live in the Authenticator, and rapd3 holds copies to work from. rapd3 may keep more about a project than the Authenticator does.

Between the two stands a connector: a program of its own, run beside the hub. It brings the home's records into rapd3 and carries the changes people make in rapd3 back, giving the home's answer to each. It talks to rapd3 only through a published HTTP interface, so another site can write one for its own system, in any language, without changing rapd3. NE-CAT's belongs to `rapd3-necat`; the core knows nothing of the Authenticator.

## Why

People will enter projects and samples in remote and in rapd3 alike. Two systems that both own a record drift apart, and collection reads the Authenticator's. One home for each kind settles which is right, and a program at the boundary keeps what is particular to a site out of the core.

## Considered Options

- **Sheets uploaded in remote only.** Simpler, and first recommended. The maintainer wants both.
- **rapd3 writes to the Authenticator's database.** Rejected: it would go around the checks the Authenticator makes, and need more than the read-only access of ADR 0009.
- **A plugin inside the hub.** Rejected: it ties a site to Python and to rapd3's own code, and its faults would be the hub's.

## Consequences

- Where no connector takes changes, a field a feed sends cannot be changed in rapd3, and a sample sheet's check says so for each one.
- The hub keeps changes until they are answered, and the pages show them as waiting or refused.
- Users, groups and memberships may be changed through a connector as well as projects and samples, since rapd3's pages manage groups (maintainer, 2026-12-23).
- ADR 0009's reading of the Authenticator's database becomes one part of NE-CAT's connector.
