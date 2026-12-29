# Corroborate

> Source code is on the [`ai-assisted`](https://github.com/ChrisQGeorge/Corroborate/tree/ai-assisted) branch. This branch
> holds the design documentation; the setup and test commands below apply to that branch.

Corroborate is a collaborative evidence-linking and timeline platform for public records. It connects time-stamped
statements from investigative files with independent public records that corroborate, contradict or contextualise
them, and keeps each connection as a permanent, citable, peer-reviewed object. It points into sources and does not
host or redistribute them. The full product definition is in [`docs/design/00-SDD.md`](docs/design/00-SDD.md).

## Local client

To try linking documents on your own computer, without the server stack described below, see
[`client/README.md`](client/README.md). It is a small separate app in [`client/`](client/).

## Status

**Early development; not production ready.** The repository holds the foundation (phase M0): a hardened login stack
(Keycloak behind oauth2-proxy behind Caddy), a minimal API (`GET /api/me`), a placeholder single-page application,
tests, static analysis and CI workflows. The evidence catalog, graph and contribution workflow are designed but not
built. The staging and production overlays have not been booted against a real domain, ACME issuance or mail relay,
and the edge workflow has not run end to end on GitHub.

## Architecture

```
browser -- TLS --> Caddy (edge) --+-- /auth/*   --> Keycloak --> PostgreSQL
                                  +-- /oauth2/* --> oauth2-proxy (BFF) --> Valkey (sessions)
                                  +-- /api/*    --> CSRF gate, forward_auth --> api (FastAPI)
                                  +-- /*        --> web (static SPA on nginx)
```

Security-relevant functions use off-the-shelf components; the project's own code is a small amount of glue.

| Service | Image | Role | Project code |
|---|---|---|---|
| caddy | caddy 2.11.9 (alpine) | TLS edge, Host pinning, header scrubbing, CSRF gate, `forward_auth` | configuration only (`caddy/`) |
| oauth2-proxy | oauth2-proxy v7.15.6 (alpine) | OIDC code + PKCE client, session cookie, sessions in Valkey | configuration only (`oauth2-proxy/`) |
| keycloak | Keycloak 26.6.4 | identity, MFA and passkeys, registration, mail verification | configuration only (`keycloak/`) |
| keycloak-db | PostgreSQL 17.12 (alpine) | Keycloak storage | none |
| valkey | Valkey 9.2.2 (alpine) | revocable session store | none |
| mailpit | Mailpit v1.35.1 | development SMTP sink and web UI (dev only) | none |
| api | Python 3.13 slim, FastAPI | `GET /api/me`; trusts identity headers from the proxy hop only | `api/` |
| web | nginx-unprivileged 1.31.7, Vite + React | static landing page and `/app` placeholder; no token in the browser | `web/` |

OpenFGA (authorization) and Dolt (versioned data) are part of the design and appear as TODO entries in
`docker-compose.yml`. Compose consists of a base file plus one overlay each for dev, staging and prod; see
[`docs/environments.md`](docs/environments.md). Image pins and their rationale are in
[`docs/design/06-operations.md`](docs/design/06-operations.md) §9.

## Quick start (development)

Requirements: Docker with Compose and BuildKit. The web tests also need Node.

The stack answers only to the hostname `corroborate.test`, so map it to the loopback address first:

```
127.0.0.1 corroborate.test
```

Add that line to `/etc/hosts` (on Windows, `C:\Windows\System32\drivers\etc\hosts`, edited as Administrator). Then:

```
scripts/init-secrets.sh                # creates .env and secrets/dev/ with random values
docker compose up -d --build
tests/scripts/seed-test-user.sh        # creates the test user
tests/scripts/export-ca.sh             # writes ./caddy-root-ca.crt
```

Trust `caddy-root-ca.crt` so the browser accepts the development certificate:

| System | Command |
|---|---|
| Linux (Debian, Ubuntu) | `sudo cp caddy-root-ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates` |
| macOS | `sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain caddy-root-ca.crt` |
| Windows | `certutil -addstore -user Root caddy-root-ca.crt` |

Firefox keeps its own store (Settings → Privacy & Security → Certificates → View Certificates → Authorities →
Import, or set `security.enterprise_roots.enabled`). Each `caddy_data` volume has its own CA, so a new volume or
machine requires a new import. Read the [local CA notes](docs/implementation-notes.md#local-certificate-authority)
before trusting it system-wide.

| URL | Content |
|---|---|
| https://corroborate.test:8443 | the application (landing page, Log in / Register, `/app` after login) |
| https://corroborate.test:8443/auth/ | Keycloak (admin console at `/auth/admin/`; bootstrap credentials `KC_ADMIN` / `KC_ADMIN_PASSWORD` in `.env`) |
| http://localhost:8025 | Mailpit, which catches all outgoing mail (development only, plain HTTP) |

Only ports 8443 (Caddy) and 8025 (Mailpit) are published. Mailpit binds to all interfaces by default; set
`MAILPIT_BIND=127.0.0.1` in `.env` to keep it local. Requests to `https://localhost:8443` or an IP address are
refused, because the Host header must match the TLS SNI and equal `corroborate.test`.

### Logging in

The test user's name and password are `TEST_USER` and `TEST_USER_PASSWORD` in the gitignored `.env`
(`grep ^TEST_ .env`). The seed script is idempotent and resets the password to the `.env` value. **Log in** goes
through the Keycloak form to `/app`; **Log out** ends both the proxy session and the Keycloak SSO session.
**Register** creates a real account, which requires email verification through the link delivered to Mailpit.

Passkeys and TOTP are set up in the account console
(`https://corroborate.test:8443/auth/realms/corroborate/account/`, **Account security → Signing in**). Passkeys use
the RP ID `corroborate.test`, with user verification and a resident key required. These flows are not covered by the
headless smoke test, and the default browser flow is not customised; if the login page offers no passkey option,
the flow configuration is the place to change.

## Tests

```
make help          # list all targets
make test-api      # API unit tests (inside the Docker test stage)
make test-web      # web typecheck, tests and build
make static        # all static scanners
```

Edge and smoke tests run against a live stack. Details are in [`docs/testing.md`](docs/testing.md).

## Security model

- **Edge.** Caddy rejects any Host other than the public name (421) and enforces `strict_sni_host`. Client-supplied
  `X-Forwarded-*`, `Forwarded`, `X-Real-Ip` and `X-Auth-Request-*` headers are stripped before Caddy sets its own.
  oauth2-proxy runs with `--reverse-proxy` only because Caddy is the sole hop.
- **Authentication.** Path routing at Caddy decides authentication. There are no `skip-auth-*` rules, no
  `trusted_ips` and no API-route bypass.
- **BFF sessions.** The browser never holds a token. The cookie `__Host-corroborate` (Secure, HttpOnly,
  SameSite=Lax, Path=/, no Domain) is an opaque id; the session lives in Valkey and is revocable, and logout destroys
  it. Access tokens last 5 minutes, refresh tokens rotate with revocation on reuse, and Remember Me gives 30-day SSO.
- **CSRF.** SameSite=Lax, and Caddy refuses `POST`/`PUT`/`PATCH`/`DELETE` on `/api/*` (403) without
  `X-Requested-With` and a matching `Origin`, before `forward_auth`.
- **API identity.** The API receives exactly `X-Auth-Request-User` (the Keycloak username) and
  `X-Auth-Request-Email`, copied from the oauth2-proxy auth response. It sits on an `internal: true` network and is
  not published.
- **Container hardening.** `no-new-privileges`, `cap_drop: ALL`, non-root where the image allows, read-only root
  filesystem with tmpfs, healthchecks, images pinned by tag and digest, secrets delivered as files. Exceptions are
  listed in the [implementation notes](docs/implementation-notes.md#hardening-exceptions).

The full model is in [`docs/design/04-security-and-threat-model.md`](docs/design/04-security-and-threat-model.md).

### Component choices

These follow a review of 2026 advisories.

- **Keycloak rather than Zitadel.** Zitadel had three criticals in Dec 2026 in its core organisation/project model
  (CVE-2026-155592/-155594/-155597), plus Login V2 missing authentication, host-header reset poisoning and an MFA
  bypass. Keycloak's 2026 CVEs are in features this deployment disables: Authorization Services (CVE-2026-9800), JWT grant
  (CVE-2026-1486, -1609), SAML (CVE-2026-2603, -2092), ROPC (CVE-2026-9792) and token exchange (CVE-2026-9704). Accordingly `--features-disabled`
  covers authorization, token exchange, JWT grant, device, CIBA, scripts, impersonation, Kerberos and others; there
  are no SAML clients; and `directAccessGrantsEnabled` is false on the application client.
- **oauth2-proxy.** Three 9.1 authentication bypasses (CVE-2026-34457, CVE-2026-40575 and CVE-2026-76835, the last a bypass of the
  fix) all rely on skip-auth rules combined with spoofed headers. The version is pinned to 7.15.6 (18 CVEs closed)
  and no skip-auth rules exist.
- **Host and forwarded headers.** The common thread is that client-supplied `Host` and `X-Forwarded-*` are never
  trusted.
- **Starlette "BadHost"** (CVE-2026-48710, -48818). Starlette 1.11.1 (at least 1.1.0 is required) with
  `TrustedHostMiddleware`; no docs or OpenAPI endpoints.
- **No Next.js**, after a year of RSC/Flight remote-code-execution flaws (including CVE-2026-126187). The SPA is a static
  Vite + React build behind nginx, with no server-side rendering, no inline script or style, and CSP
  `script-src 'self'`.
- **OpenFGA**, when added: version 1.18 or later (cache-key collisions CVE-2026-33729, -41131 and -48096; Check enforcement
  CVE-2026-24851 and -34972; MySQL case sensitivity CVE-2026-55170), caches off, its own PostgreSQL, not Dolt or MySQL.

## Not production ready: planned hardening

- Real domain and DNS with ACME certificates, a long HSTS lifetime and a preload decision. Passkeys bind to the RP
  ID, so changing the domain invalidates them.
- Access restrictions for the identity provider's administration endpoints, removal of the bootstrap grant used by
  admin scripts, and a documented policy on who may register and log in.
- A web application firewall (Coraza with the OWASP Core Rule Set), CrowdSec, rate limits, request size limits and a
  CDN or DDoS front.
- Real SMTP with SPF, DKIM and DMARC.
- An optimised Keycloak image so its root filesystem can be read-only, and a passkey-first login flow.
- Refreshing base images, with automated dependency and digest updates.
- A secret store for production values, backups with a restore drill, and SBOM generation and signing.

## Roadmap

Delivery phases are defined in [`docs/design/00-SDD.md`](docs/design/00-SDD.md) §11.

| Phase | Scope |
|---|---|
| M0 Bones | login stack, API and SPA placeholder |
| M1 Catalog + pointers | versioned data, source adapters, catalog review, authorization model |
| M2 Graph read | entities, events, statements, computed status, timelines |
| M3 Contribution workflow | change requests, validation, review routing, locks |
| M4 Layers + forks | map, graph view, forks, entity merge and split |
| M4b Local client | local profile, public snapshots, change bundles |
| M5 Hardening + private beta | edge protection, transparency log, backups, penetration test, legal pages |
| M6 Public launch | gated on legal review |

Cross-cutting work:

- [ ] A production release process with automated testing and hardening checks (TLS requirement settings, security
      headers). Proposed in [design 07](docs/design/07-ci-cd-pipeline.md).
- [ ] A production readiness review of the whole application.
- [ ] Automated CVE remediation in CI/CD. Detection and fixed-version reporting exist (`static.yml`); automated update
      proposals are not configured.

## Documentation

- [Documentation index](docs/README.md)
- [Software design document](docs/design/00-SDD.md)
- [Environments](docs/environments.md)
- [Testing](docs/testing.md)
- [Implementation notes](docs/implementation-notes.md)
- [Open issues](docs/design/OPEN-DECISIONS.md)
