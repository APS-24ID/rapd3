# NE-CAT signs in through the Authenticator's OpenID Connect provider

*Decided by the maintainer on 2026-12-03. Replaces Auth0 as NE-CAT's sign-in in `docs/research/rapd3-phase1-plan.md` section 3.1 and decision 2 of section 8.1.*

At NE-CAT, a person signs in to rapd3 through the Authenticator's own OpenID Connect provider, on its `oauth` branch, using rapd3's generic OIDC component. rapd3 is a confidential client using the authorization code flow with PKCE. The token's `sub` is the Authenticator's user id, which is also the rapd3 user id, because fed records keep their ids (ADR 0001). rapd3 takes only the person's identity from the token. Their groups, roles and staff flag come from rapd3's own records, which the feed fills (ADR 0009). Auth0, or any other OIDC provider, stays available by configuration. A personal system keeps its single local user.

## Why

NE-CAT's users already have Authenticator accounts, and the feed already gives rapd3 their records under the Authenticator's ids. Signing in through the same system means a token's subject is the record id, with nothing to match by email. rapd3 also stores no passwords and handles no logins itself, which is what the maintainer asked for. The provider exists. It still needs merging, deploying and a client registered for rapd3, but that is less than the Auth0 route still needed.

## Considered Options

- **Auth0, as in RAPD 2's branches `328-auth0` and `330-agent-auth0`.** The plan's earlier choice. Not used at NE-CAT: those branches are not merged, it adds an outside service between NE-CAT's users and their own accounts, and a person has to be matched to their record by email. It remains a setting.
- **Taking groups and roles from the token's claims.** Rejected. The feed already carries them. Two sources would disagree, and a token keeps old claims until it expires.
- **rapd3 checking passwords against the Authenticator's hashes.** Rejected. rapd3 would then handle passwords, and the feed's role would have to read the hashes.

## Consequences

- M2 starts without the provider, testing sign-in against a local test provider, and cannot finish until the `oauth` branch is merged and deployed and rapd3's client is registered with it. If it is late, M3 and M4 go ahead and that one check waits. Auth0 is not used at NE-CAT even as a stopgap, since it would bring back matching by email (*amended 2026-12-06*, P 8.1 decision 36; before, Auth0 by configuration was the fallback).
- Until sign-in is configured, the hub listens only on localhost and refuses to start on another address. *Amended 2026-12-20:* the generic OIDC component is built, behind `rapd3 start --sign-in FILE`; with it on, the hub may also serve over HTTPS on another address (`--listen`). Until the feed fills user records, the file lists the subjects who may sign in.
- The command line signs in through the same provider with the device flow, falling back to a loopback redirect; tokens are kept in `~/.config/rapd3/`, mode 600.
- A person can sign in only once the feed has their user record. Access follows from the fed memberships, so a membership removed in the Authenticator takes effect as soon as the change stream delivers it, without waiting for the token to expire.
- The Authenticator's provider must accept a confidential client. Its branch was read with public clients in mind, so this is checked when rapd3's client is registered; if it cannot, rapd3 registers as a public client with PKCE.
