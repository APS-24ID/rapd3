# NE-CAT signs in through the Authenticator's OpenID Connect provider

*Decided by the maintainer on 2026-12-03. Replaces Auth0 as NE-CAT's sign-in in `docs/research/rapd3-phase1-plan.md` section 3.1 and decision 2 of section 8.1.*

At NE-CAT, a person signs in to RAPD3 through the Authenticator's own OpenID Connect provider, on its `oauth` branch, using RAPD3's generic OIDC component. RAPD3 is a confidential client using the authorization code flow with PKCE. The token's `sub` is the Authenticator's user id, which is also the RAPD3 user id, because fed records keep their ids (ADR 0001). RAPD3 takes only the person's identity from the token. Their groups, roles and staff flag come from RAPD3's own records, which the feed fills (ADR 0009). Auth0, or any other OIDC provider, stays available by configuration. A personal system keeps its single local user.

## Why

NE-CAT's users already have Authenticator accounts, and the feed already gives RAPD3 their records under the Authenticator's ids. Signing in through the same system means a token's subject is the record id, with nothing to match by email. RAPD3 also stores no passwords and handles no logins itself, which is what the maintainer asked for. The provider exists. It still needs merging, deploying and a client registered for RAPD3, but that is less than the Auth0 route still needed.

## Considered Options

- **Auth0, as in RAPD 2's branches `328-auth0` and `330-agent-auth0`.** The plan's earlier choice. Not used at NE-CAT: those branches are not merged, it adds an outside service between NE-CAT's users and their own accounts, and a person has to be matched to their record by email. It remains a setting.
- **Taking groups and roles from the token's claims.** Rejected. The feed already carries them. Two sources would disagree, and a token keeps old claims until it expires.
- **RAPD3 checking passwords against the Authenticator's hashes.** Rejected. RAPD3 would then handle passwords, and the feed's role would have to read the hashes.

## Consequences

- M2 cannot finish sign-in until the `oauth` branch is merged and deployed and RAPD3's client is registered with it. Auth0 by configuration is the fallback.
- A person can sign in only once the feed has their user record. Access follows from the fed memberships, so a membership removed in the Authenticator takes effect as soon as the change stream delivers it, without waiting for the token to expire.
- The Authenticator's provider must accept a confidential client. Its branch was read with public clients in mind, so this is checked when RAPD3's client is registered; if it cannot, RAPD3 registers as a public client with PKCE.
