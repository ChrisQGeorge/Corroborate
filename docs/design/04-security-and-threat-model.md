# 04 — Security architecture and threat model

- Status: Draft v0.1
- Date: 2026-12-18
- Parent: SDD §8, NFR-1..7
- Revised: 2026-12-22 (ADR-0014)

## Purpose and scope

This document defines the security architecture and threat model of Corroborate. The method is STRIDE per trust boundary plus abuse cases. The CVE evidence comes from a web sweep dated 2026-12-18; it is aggregator data, and each GHSA is to be verified before a version is pinned.

## Requirements

The design addresses NFR-1 to NFR-7 of the SDD:

- NFR-1: OWASP ASVS 5.0 Level 2 as the web application baseline, with Level 3 controls for authentication and session management.
- NFR-2: no credential, token or session secret reaches browser JavaScript.
- NFR-3: client-supplied forwarding and identity headers are stripped at the edge; identity headers are trusted only on the internal hop.
- NFR-4: components are pinned to versions free of known critical or high CVEs at release, with automated CVE scanning.
- NFR-5: no third-party analytics or tracking; IP addresses in access logs are kept at most 7 days.
- NFR-6: contributor identities are held only by the identity provider and edge logs, never in the data repository.
- NFR-7: `main` heads are published to a signed, append-only transparency log.

## 1. Assets
| Asset | Why it matters |
|---|---|
| A1 Contributor identities (email, IP, account linkage) | Doxxing and harassment of researchers on a hostile topic |
| A2 Integrity of `main` | The entire value proposition is trustworthy chains |
| A3 Reviewer/moderator privileges | Capture = ability to bless false content or suppress true content |
| A4 Availability of read paths | Likely DDoS target |
| A5 Session cookies and refresh tokens | Account takeover |
| A6 Privacy of persons in the graph (victims, private persons) | Real-world harm |
| A7 Operator identity and safety | Maintainer exposure to harassment and targeting (SDD R5) |

## 2. Adversaries
Trolls and brigades; motivated parties wanting content removed or inserted; doxxers targeting contributors or victims; commodity scanners and botnets; a well-resourced actor (legal pressure, DDoS, targeted phishing); insiders (a rogue reviewer or moderator).

## 3. Controls by layer

### 3.1 Edge (Caddy)
- TLS 1.2+/1.3 only; HSTS; automatic certificates. HSTS preload is a later decision and is not set.
- **Header hygiene, the lesson of 2026's CVEs:** Starlette BadHost (CVE-2026-48710), the oauth2-proxy X-Forwarded-Uri bypasses (CVE-2026-40575, -76835, and the User-Agent health-check bypass -34457), and Zitadel host-header reset poisoning (-135175) each trusted a client-written header. Caddy therefore: answers only configured hostnames (unknown Host → 421/close); removes every inbound `X-Forwarded-*`, `Forwarded`, `X-Real-IP`, `X-Auth-Request-*` and `X-Forwarded-User/Email`, then sets its own; never forwards client `Authorization` to the api.
- **Auth decided by routing, not by skip rules**: public read paths go to the api directly and carry no identity; write and account paths go through oauth2-proxy. oauth2-proxy has no `skip_auth_*` configuration at all.
- **CSRF gate**: `POST/PUT/PATCH/DELETE` on `/api/*` require `X-Requested-With: corroborate` AND `Origin` equal to the site origin; else 403. Together with SameSite=Lax this blocks cross-site form and fetch writes.
- Security headers: CSP `default-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'` (tile and map hosts added explicitly); `X-Content-Type-Options: nosniff`; `Referrer-Policy: strict-origin-when-cross-origin`; `Permissions-Policy` minimal; COOP/CORP same-origin.
- **Administration is not public.** The public listener serves `/auth` by allow-list (the application realm and static resources) and refuses encoded or non-canonical targets. The admin console, admin API and `master` realm are on a second listener published on the host's loopback address only.
- **Limits.** Login, registration, credential reset, `/oauth2` and `/api` requests are rate limited per client address by a separate `ratelimit` service; if it is down those paths fail closed. Request bodies are limited to 1 MB and headers to 64 KB, and slow requests are cut off. Values are in the [implementation notes](../implementation-notes.md#rate-limits-size-limits-and-client-addresses).
- Phase M5: Coraza WAF with OWASP CRS (paranoia level 2, tuned); CrowdSec bouncer; CDN or DDoS shield in front (trade-off: a third party sees traffic; R5).

### 3.2 Identity (Keycloak)
- Version pinned by digest (26.8.4), built locally with a breached-password list and a small account-event extension. Disabled: Authorization Services/UMA (CVE-2026-9800), SAML (-2603, -2092), direct access grants/ROPC (-9792), token exchange (-9704), JWT authorization grant preview (-1486, -1609), identity-provider linking (no social login in v1). The admin console is reachable only through the loopback operator listener (§3.1).
- Registration verifies the email address before a password is set. Password policy: length ≥12, not the username or address, not on a pinned breached-password list. Brute-force detection: temporary lockout with backoff after 5 failures; permanent lockout off.
- Second factor: a passkey or one-time code is optional for ordinary accounts. Accounts with `moderator` or `admin` sign in by passkey only, enforced at sign-in (not per request). The `master` realm requires a second factor once `scripts/harden-master-realm.sh` has run.
- No phone or SMS attributes in the user profile (the declarative user profile restricts attributes to username, email and an optional pseudonym, plus one administrator-only field).
- Recovery and account changes: a reset link lasts 5 minutes, works once, and is retired by a password change or a newer request. A password change or reset ends the account's other sessions. Sensitive changes ask for the password again when the last sign-in is older than 5 minutes. A new email address is confirmed first, and the old address is told. An unconfirmed change does not affect sign-in. A verification link for a new account lasts 1 hour. Recovery by mail asks for an existing one-time code and does not replace it.
- Events: login events are kept 7 days; admin events are kept without expiry.
- Tokens: access 5 min; SSO idle 30 min, SSO max 10 h; Remember Me idle 30 d, max 90 d; refresh token rotation on, max reuse 0 (a reused refresh token revokes the session).
- The realm file is applied only when the realm does not exist yet; an existing database does not receive later changes.

### 3.3 Sessions (oauth2-proxy + Valkey), the BFF
- Code flow with PKCE (S256) and state, handled by oauth2-proxy. The proxy checks the ID token `nonce`.
- Cookie `__Host-corroborate_session` (the current configuration names it `__Host-corroborate`): Secure, HttpOnly, SameSite=Lax, Path=/, no Domain. The value is a session ticket; tokens live in Valkey, encrypted with `cookie_secret`.
- Valkey: no published port; password and ACL; `protected-mode yes`; persistence on for the session DB, so restarts don't log everyone out.
- Logout: oauth2-proxy `/oauth2/sign_out` with `rd=` set to the Keycloak end-session endpoint (`id_token_hint`), clearing both sessions. "Log out everywhere" is "Sign out all devices" in the Keycloak account console: it ends every Keycloak session, and oauth2-proxy drops its own sessions at the next refresh, at most 4 minutes later. The api holds no session code (ADR-0010), so it is not immediate. No limit is set on parallel sessions.
- The browser never sees an access, refresh or ID token.

### 3.4 Application (FastAPI)
- Shares a network only with the edge (`api_net`), with no route out; `TrustedHostMiddleware` with the internal hostnames; Starlette ≥1.1.0.
- Identity: a single dependency reads `X-Auth-Request-User`, which carries the Keycloak `sub`; username and email are display only. A protected route answers 401 unless exactly one such header holds a canonical UUID. The api trusts it because only the edge can reach it over the network; processes on the docker host are outside that boundary. The edge suite checks that a spoofed header through the public edge is ignored.
- Every route declares its access rule and has a row in the role table (`tests/api/access_matrix.py`). The declaration does not enforce anything by itself.
- Authorisation: every mutating endpoint and privileged read calls OpenFGA `Check` (`05-authorization-model.md`). Deny by default. No role logic hand-coded in handlers beyond calling `require(relation, object)`.
- Input: Pydantic strict models; length caps; EDTF validated by a parser; URLs validated as http or https. Source content is read only from trusted-source hosts (§3.9).
- Output: JSON only; the SPA renders text as text (no `dangerouslySetInnerHTML`); Markdown in talk pages rendered with a sanitiser and a strict allowlist.
- Rate limits per account and per IP (Valkey token buckets) on writes, proposals, talk posts and resolve calls.

### 3.5 Authorisation engine (OpenFGA)
- ≥1.18.0 (CVE-2026-55689). **Check query cache and iterator cache OFF** (CVE-2026-33729, -41131, -48096 are cache-key collisions). Own Postgres datastore, never MySQL or Dolt (CVE-2026-55170, MySQL case-sensitivity). Avoid BatchCheck for decisions until confirmed fixed (CVE-2026-34972). Preshared-key auth between api and OpenFGA; no published port.

### 3.6 Data stores
Dolt, Postgres (×2) and Valkey: unique credentials per service; least-privilege SQL users (the api's Dolt user cannot `DOLT_RESET --hard`, cannot push or alter remotes; branch-protection logic is enforced by the api and audited); no published ports; encrypted backups.

Built today: a manual, encrypted backup and tested restore of the Keycloak database ([06 §3](06-operations.md)). The other stores do not exist or are not backed up.

Container networks are split one per link ([implementation notes](../implementation-notes.md#networks)); traffic between containers is not encrypted.

### 3.7 Frontend
Static Vite + React build, no server-side rendering. Next.js is rejected because React Server Components had a year of critical bugs: React2Shell (CVE-2025-55182/-66478), then DoS CVE-2026-23864 and -23869, the May 2026 batch including -23870, and the typed-array RCE CVE-2026-126187. A static SPA has no server-side component attack surface. Dependencies locked; `npm audit` and Trivy in CI; Subresource Integrity on built assets.

### 3.8 Supply chain and runtime
Images pinned by tag (+digest in production); Trivy scan in CI and weekly; containers `read_only: true` where possible, `no-new-privileges`, `cap_drop: [ALL]`, non-root users; secrets via SOPS-encrypted files (production, planned) or a gitignored `.env` (dev); Dependabot for update PRs (configured, active once on the default branch). A signing and SBOM workflow exists and has never run (OD-17).

### 3.9 Contributed links and outbound requests (ADR-0014)
**Trusted-source list.** Content is fetched only from listed hosts; the list starts with `.gov` and CourtListener (`www.courtlistener.com`), and other hosts are added one at a time [Accepted]. For every other URL nothing is read, parsed, excerpted or stored. Rules for the list [Proposed]:
- It is a file in the repository and changes only through a reviewed pull request.
- `https` only. The parsed hostname is matched, not the URL string: for `.gov`, the final label is exactly `gov`; named hosts match exactly. A look-alike suffix (`x.gov.example.com`, `x.gov.uk`), userinfo, a trailing dot, an internationalised name and an IP address do not match. A host part that contains a backslash, a control character or percent-encoding is refused, so that two parsers cannot read two different hosts from it.
- Every redirect hop must also be on the list and pass the public-address check below, so an open redirect on a listed site cannot leave the tier.
- Listed means "may fetch", not "safe": extraction is sandboxed with size and time caps, and output is rendered as plain text, never HTML.

**Containment** [Proposed; not built]. Listed hosts are presumed safe, and the fetch worker is hardened like the other containers: non-root, read-only, capabilities dropped, no secrets, size and time limits.
- A file is hashed before it is parsed (design 02 §6).
- A content-type allowlist (HTML, text, PDF). No JavaScript execution and no unpacking of archives.
- The application never relays a page, script or file from a source. Readers get extracted plain text and an outbound link.

**Defacement** [Accepted]. A checksum mismatch and approval by a person are the only controls (design 02 §6).

**Outbound access** [Accepted; not built]. One background worker fetches listed sources, pings other links and sends the archive request. It is the only application component with outbound network access; the api has none. There is no separate link-checking service. How the transparency signer and the public snapshot publisher deliver their output under this rule is not yet specified.

**Address guard** [Proposed; not built]. It lives in one shared function that every outbound request must use:
- http and https on ports 80 and 443 only.
- The name is resolved and every non-public address is refused (IPv4, IPv6 and IPv4-mapped forms: loopback, private, link-local, shared, multicast, unspecified and reserved ranges). The connection is made to the exact address that was checked, so a second lookup cannot change it.
- Each redirect is checked again in the same way, with at most 3.
- Short timeouts. No cookies or credentials.

**Archive request** [Accepted; mechanics proposed]. On submission the application asks archive.org, a fixed host, to save a copy. The submitted URL is passed as data and never chooses the destination. Failure never blocks a submission.

**Liveness check** [Proposed]. It applies to URLs outside the list. A check is still the server contacting an address that a stranger chose, so it goes through the address guard, and in addition:
- HEAD, falling back to GET with the response body never read.
- Rate limits per domain and per account.
- The submitter sees only alive, dead or unknown: never status text, timing or headers.

**Display** [Proposed]. The link rules of design 02 §6 apply: `rel="nofollow ugc noopener noreferrer"`, a visible domain, http and https only, a moderator-run domain blocklist and a lookalike-domain warning.

## 4. STRIDE summary (selected)

| Boundary | Threat | Control |
|---|---|---|
| TB1 | Spoofing identity via injected headers | Edge strips identity and forwarding headers; only the edge shares a network with the api; spoof tests |
| TB1 | CSRF on writes | SameSite=Lax + required custom header + Origin check |
| TB1 | DoS | CDN shield, CrowdSec, rate limits, cacheable reads, degraded static mode |
| TB2 | Elevation via a missed authz check | OpenFGA deny-by-default helper; endpoint test matrix (each role × each endpoint) |
| TB3 | Tampering with `main` | Merges only via the CR workflow; transparency log; audit log; backups |
| TB4 | SSRF via a contributed URL | One shared outbound function: refuse non-public addresses and connect to the checked address; re-check each redirect; results reduced to alive, dead or unknown; no outbound access for the api (§3.9) |
| TB4 | Contributed URL used to scan or hammer a third party | Ports 80 and 443 only; per-domain and per-account rate limits; no status detail returned |
| TB4 | Content read from an arbitrary address | Exact trusted-host matching, on every redirect hop (§3.9) |
| TB4 | Trusted site defaced or altered | Checksum mismatch against the reviewer-approved pin; excerpt hidden and re-validation by a person required (design 02 §6) |
| TB4 | Malicious source content (PDF exploits, script in a page) | Hardened fetch worker, hash before parse, content-type allowlist, plain-text output only, no source bytes relayed (§3.9) |
| Insider | Rogue reviewer blesses junk | N-approval on hot scopes, audit, after-the-fact reversal by CR, role revocation |
| Insider | Operator silently rewrites history | Transparency log; published takedown entries; two-person rule for rewrites |
| Privacy | Doxxing contributors | Pseudonyms; no emails or IPs in data; IP log retention ≤7 days; Keycloak not exposed for enumeration (CVE-2026-23511 class: uniform login error messages) |
| TB1 | Malicious or lookalike link shown to readers | Link attributes, visible domain, lookalike warning, domain blocklist, malicious-link flag (§3.9) |
| Insider | Flags used to suppress true evidence | Per-account limits; flags lead to review, never automatic removal; flagger and item author cannot resolve (design 03 §11) |
| Privacy | Victim identification | Review checklists; pointers to withdrawn items break; takedown SLA |

## 5. Abuse cases
- AC1 A fake "court filing" site is proposed as a source → catalog review checks domain ownership and publisher; `derived_from` lineage; after-the-fact rejection cascades (D11).
- AC7 A linked page is changed after approval to show something else → detected for trusted sources by the passage hashes; not detected outside the list (ADR-0014), where readers flag it, reviewers reject it, dependants re-review.
- AC8 A brigade flags accurate evidence → limits per account; flags only queue a review.
- AC9 A government site is defaced → the checksum no longer matches, the excerpt is hidden and a reviewer re-validates. A page already altered at the first read is not caught by a hash; the reviewer's approval of the exact version is the control.
- AC2 A brigade floods CRs to bury a timeline → per-account rate limits, new-account review throttling, lock.
- AC3 Account farm → email verification, PoW CAPTCHA, IP reputation, reviewer eligibility thresholds (accounts are not reviewers by default).
- AC4 A legal threat demanding removal of a true, sourced event → legal review path (OD-8), counsel, transparency report; never silent removal.
- AC5 A contributor posts a victim's name in a paraphrase → reviewer rejects; if merged, takedown rewrite + audit.
- AC6 A session cookie stolen from a contributor's machine → 5-min access tokens; refresh reuse detection; "log out everywhere"; new-device notification email (Keycloak event listener, M5).

## 6. Security test plan (CI gates)
1. Spoofed `X-Auth-Request-User` to every public route → never authenticated.
2. Writes without `X-Requested-With` or with a foreign `Origin` → 403.
3. Role × endpoint matrix from the OpenFGA model → expected allow/deny. The harness is in place (`tests/api/access_matrix.py`); it covers authentication only, and the role rules are planned.
4. Unknown Host header → rejected at the edge.
5. Session: logout invalidates the server session (replaying the cookie → 401); refresh reuse revokes.
6. ZAP baseline scan; Trivy (fail on critical/high with a fix available).
7. A URL outside the trusted list causes no content read; look-alike hosts and redirects off the list are refused; the shared outbound function refuses non-public addresses and no other code path makes outbound requests; a changed cited passage is never re-pinned automatically.
8. A flag cannot be resolved by the account that raised it or by the item's author.
9. Administration paths are refused at the public edge; limits answer 429 or 413; each service reaches only its own links.
10. Account behaviour on a live instance: lockout, identical sign-in and reset responses, reset links, session end, passkey rule, and alert mail.

Which gates run in continuous integration is described in [testing](../testing.md#continuous-integration).

## Not production ready: planned hardening

This document describes the target design. The following are planned and are not yet in place; some gates in §6 depend on them.

- Application-layer controls: OpenFGA-backed authorisation and roles in the api, the fetching worker with its guarded outbound function, link checks and trusted-source fetching with change detection (§3.9), evidence flags and link rules, and per-account rate limits, together with the OpenFGA and Dolt services they rely on (§3.4 to §3.6, §3.9). No code that fetches a contributed URL exists yet.
- Edge protections: web application firewall, CrowdSec and a DDoS shield (§3.1).
- Immediate sign-out everywhere, an operator procedure for ending all sessions, and notices to users about suspicious sign-ins.
- Backup scheduling, retention and an off-site copy; a secret store; signed images with an SBOM; a staging or production boot.

## Open issues

- OD-8: legal review before launch, which the legal review path in AC4 depends on.
