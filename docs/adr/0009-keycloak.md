# ADR-0009: Keycloak as the identity provider

- Status: Proposed (approach accepted)
- Date: 2026-12-18

## Context
Off-the-shelf, self-hosted identity was required. Zitadel had three critical (9.6–9.9) December 2026 CVEs in its core organisation/project model, plus Login V2 auth, MFA-bypass and host-header bugs. Keycloak's 2026 CVEs sit mostly in features that can be disabled.

## Decision
Keycloak 26.6.x+ with Authorization Services, SAML, ROPC, token exchange, JWT grant and IdP linking disabled. Passkeys + TOTP, email verification, no phone. Realm as code.

Amendment 2026-12-22: the deployed version is 26.8.4. Keycloak is built locally from the pinned image with a password list and a small event extension; TOTP and passkey rules are in design 04 §3.2.

## Consequences
Heavier (JVM). A well-understood attack surface with a large user base and Red Hat backing.

## Alternatives considered
Zitadel (withdrawn from consideration because of the CVEs above). Authentik. Ory Kratos+Hydra (more assembly). SaaS (rejected: third-party custody of identities).
