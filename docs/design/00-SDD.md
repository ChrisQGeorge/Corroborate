# Corroborate — Software Design Document

| | |
|---|---|
| Document | SDD-000, the master design document |
| Status | **Draft.** The scope is not final. |
| Version | 0.1, 2026-12-18 |
| Authors | ChrisQGeorge (maintainer) |
| Companion docs | `01-data-model.md`, `02-evidence-pointers.md`, `03-contribution-and-review.md`, `04-security-and-threat-model.md`, `05-authorization-model.md`, `06-operations.md`, `../adr/*`, `OPEN-DECISIONS.md` |

Requirement keywords MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119. Every decision carries a status tag: **[Accepted]** marks a decision made by the maintainer, on 2026-12-18 unless a later date is given; **[Proposed]** marks a proposal that is not yet agreed. Requirements trace to ADRs and to the open-decision register (OD-n).

---

## 1. Purpose and scope

### 1.1 Problem
Millions of pages of investigative records relating to the Epstein investigation are now public: FBI interview reports (302s), flight logs, depositions, financial records and court filings. Independent researchers keep redoing the same work because:

- **Silos.** Existing tools treat the released files as a closed universe. A statement inside an FBI memo is hard to connect to outside public records such as corporate registries, FAA data, property deeds and news archives.
- **Lost work.** A verified connection (a driver's 302 ↔ a flight log ↔ a local record) ends up in a social thread or a private spreadsheet. It never becomes permanent, searchable infrastructure.
- **Rigid knowledge bases.** Wiki-style sites summarise *who people are*. They don't map *when* overlapping events happened across independent sources.

### 1.2 Product
Corroborate is a collaborative evidence-linking and timeline platform. It turns scattered document reading into permanent, verifiable chains of proof. Its core loop is **cross-verification**: a time-stamped statement from an investigative file, set side by side with independent public records that **corroborate**, **contradict** or **contextualise** it.

### 1.3 Audience
- Citizen investigators and OSINT researchers (contributors).
- Journalists and authors (contributors and consumers who need citable chains).
- Casual readers following visual, source-backed timelines (consumers, read-only, no account).

### 1.4 Goals
- G1. Every displayed fact is traceable, in one click, to a primary public source.
- G2. A researcher's verified connection becomes a permanent, addressable, citable object.
- G3. Timelines per person, place or event cross at shared events, and are visualised as timelines, a map and a connection graph.
- G4. Contributions are peer-reviewed before they reach the canonical record, and the review history is visible.
- G5. Security and identity are off-the-shelf and hardened. The custom code surface is kept minimal.

### 1.5 Non-goals
- NG1. Hosting, mirroring or redistributing the DOJ/Epstein files. **[Accepted]**
- NG2. Screening or redacting source documents. That is the publishing agency's job. **[Accepted]**
- NG3. Rendering verdicts on guilt or wrongdoing. The platform records what sources say and how they line up.
- NG4. Accepting offline or unpublished evidence. Material must be published publicly by a trustworthy source first. **[Accepted]**
- NG5. Arbitrary file uploads. **[Accepted]**
- NG6. A social network: no follows, DMs, feeds or reputation economy in v1.
- NG7. Native mobile apps. The web app is responsive.

---

## 2. Glossary

| Term | Meaning |
|---|---|
| **Source** | A publisher or origin of documents, such as the DOJ Epstein Library, CourtListener/RECAP, SEC EDGAR or a newspaper. It carries a trust assessment. |
| **Evidence item** | A catalogued, citable document or record from a source, e.g. EFTA00326497, or a docket entry. It lives in the *evidence catalog*. Versioned. |
| **Evidence version** | One recorded state of an evidence item. For items on trusted sources: content hash, passage hashes, retrieval time, extractor version. Other items carry no hash (ADR-0014). |
| **Pointer** | A reference *into* an evidence version: a stable key plus a locator (page, record field, text anchor). It never contains a copy of the document. Text anchors and pins exist for trusted-source items only. See `02-evidence-pointers.md`. |
| **Statement** | What a specific evidence item says, expressed as a pointer plus a neutral contributor-written paraphrase. "Driver's 302, p.4, says he drove X to Teterboro on 1999-03-12." |
| **Entity** | A person, organisation, place, aircraft, vehicle, vessel, property or account. It has aliases. |
| **Event** | Something that happened at a time (with explicit uncertainty), optionally at a place, with participant entities in roles. It is the unit of a timeline. |
| **Relationship** | A typed, time-bounded edge between entities (employee_of, spouse_of, met, owned, ...). Relationships are claims too and carry their own support. |
| **Support link** | A statement attached to an event or relationship with a stance: **corroborates / contradicts / contextualises**. |
| **Inference** | An event or relationship with no direct support, derived from named premises (other events or relationships). Always shown visually distinct. |
| **Evidence status** | Computed, never typed in: *documented*, *corroborated*, *contested*, *inferred*, *broken* (§6.4). |
| **Timeline** | A saved view (query + presentation) over the graph: per entity, place, date range or curated set. Not a separate copy of data. |
| **Change request (CR)** | A proposed set of changes on its own data branch, reviewed and then merged into `main`. The Corroborate equivalent of a pull request. |
| **Fork** | A long-lived, public, named branch of the data, maintained by a group, occasionally merged into `main`. |
| **Lock** | A moderator action that blocks new CRs touching a scope (an entity, timeline or catalog item), with a visible reason. |
| **Catalog review / graph review** | The two review gates: provenance of evidence, and reasoning of events, relationships and inferences. |

---

## 3. Settled product decisions (2026-12-18)

Rows tagged Proposed are not yet agreed.

| # | Decision | Status | ADR |
|---|---|---|---|
| D1 | No document storage for DOJ/Epstein files. Relationships and references only. | Accepted | ADR-0001 |
| D2 | Excerpts are pointers into the source, resolved at view time, not copies. Since D15, excerpts exist for trusted sources only; fallbacks apply where a source serves no text (see D2a). | Accepted | ADR-0001, ADR-0002, ADR-0014 |
| D2a | DOJ files have no text endpoint (age gate, scans, re-uploads). The pointer is EFTA ID + page, with a text anchor as an option. **Open: OD-1.** | Source survey, 2026-12-18 | ADR-0002 |
| D3 | Redaction of source documents is the publishing agency's responsibility. No victim-name list, no AI screening of sources. | Accepted | ADR-0003 |
| D4 | Moderation in the style of Wikipedia, git and peer review applies to user-authored content and to what enters timelines, not to source files. Moderators can lock. | Accepted | ADR-0004 |
| D5 | The same review bar for evidence and inference. | Accepted | ADR-0004 |
| D6 | Git-style workflow (branch, change request, review, merge, forks), all done through the app. Nobody runs git. Raw history is private; curated page history is public. | Accepted | ADR-0004, ADR-0005 |
| D7 | Dolt as the data backend (SQL with branch/merge/diff). One shared database; per-person scoping happens through ownership routing, not separate repos. | Proposed (preferred direction) | ADR-0005 |
| D8 | Code repo and data are separate. The code is public; data is managed by the app. | Accepted | ADR-0006 |
| D9 | An evidence catalog gates all citation. DOJ files are catalogued by default. Anyone may propose items. Catalog review checks provenance (accuracy, tags, true primary source, rule violations), not relevance. Usage is tracked. | Accepted | ADR-0007 |
| D10 | Submit links, don't upload. Contributors submit URLs, not files. Offline sources are not accepted. The former server-side capture step is superseded by D15. | Accepted | ADR-0008 |
| D11 | Source trust is decided by reviewer judgement, not a fixed allowlist. A source can be rejected after the fact, and its dependants go to a review queue. | Accepted | ADR-0007 |
| D12 | Off-the-shelf, hardened identity and security. Backend in Python/FastAPI. | Accepted | ADR-0009..0012 |
| D13 | Keycloak (not Zitadel), oauth2-proxy BFF sessions, OpenFGA, Caddy edge, a static React SPA (no Next.js). | Proposed (based on CVE evidence; approach accepted) | ADR-0009..0012 |
| D14 | Local fork client: a user works on their own fork locally with no approval, and approval requests are generated automatically on proposing a merge upstream. Shape proposed. | Accepted (capability); shape Proposed | ADR-0013 |
| D15 | Content is fetched and shown live only for hosts on a trusted-source list, which starts with `.gov`; a change on such a source requires re-validation. For every other URL the application never reads, parses, excerpts or stores the content; people review and flag, and at most the application checks that the link is alive. | Accepted (2026-12-22); mechanics proposed | ADR-0014 |

---

## 4. Requirements

### 4.1 Functional requirements

**Evidence catalog**
- FR-1. The system MUST maintain a catalog of evidence items. Each item has a source, a type, a stable key, a resolvable locator, tags, a description and a version history.
- FR-2. DOJ Epstein Library items MUST be catalogued by a system importer (metadata only: EFTA ID, data set, page count where known, URL), pre-approved as provenance-verified. **[Accepted]**
- FR-3. Any account MAY propose a catalog item by submitting a URL plus description and tags. It MUST NOT be possible to submit a file. **[Accepted]**
- FR-4. On proposal, the system MUST validate the URL (http or https only) and record the item. It MUST read, parse or excerpt source content only for hosts on the trusted-source list (initially `.gov`). For every other URL it MUST NOT read content and MAY only check that the link is alive. It MUST NOT store a copy of a submitted page. It asks archive.org to save one, and a failure of that request MUST NOT block or fail the submission. For a trusted source it MUST record the pin that the reviewer approves (content hash, passage hashes, extractor version, retrieval time). **[Accepted; pin contents proposed]**
- FR-5. Catalog review MUST record a decision of approve, reject or request changes, with a reason, against a checklist: description accurate, tags correct, the true primary source, publicly published by a trustworthy source, no rule violations (e.g. a victim's name in user-authored text). **[Accepted]**
- FR-6. The catalog MUST track usage of each item: count and list of the statements, events and relationships that cite it.
- FR-7. A source or item MAY be rejected after approval. Every dependent object MUST then enter a re-review queue, and the evidence status recomputes to *broken* until review completes. **[Accepted]**
- FR-8. The system MUST periodically re-check trusted-source pointers. When a cited passage changes or disappears it MUST hide the live excerpt, mark the item "source changed, awaiting re-validation" and send it and its dependants to review, and MUST NOT re-pin automatically. A failed fetch is not a change. A file MUST be hashed before it is parsed, and MUST NOT be parsed for readers unless it matches the approved version. For other links there is no change detection; the system MAY check that they are alive, reporting only alive, dead or unknown, and a dead link MUST NOT reject or remove anything. **[Accepted (re-validation and tiers); mechanics proposed]**
- FR-9. Any account MUST be able to flag an approved item, with a reason code that includes "link does not support the claim", "dead" and "malicious". Flags are limited per account, enough of them send the item back to review, and neither the flagger nor the item's author can resolve a flag. **[Accepted (flagging); limits and resolution rules proposed]**

**Graph and timelines**
- FR-10. Contributors MUST be able to create and edit entities (with aliases), events (with uncertain time, place and participants in roles), relationships (typed, time-bounded) and statements (pointer + paraphrase).
- FR-11. Every event and relationship that is not an inference MUST have at least one supporting statement before it can be merged. Guiding rule: no connection is saved without a primary receipt.
- FR-12. Inferences MUST name their premises (other events or relationships), MUST be visually distinct, and MUST be flagged automatically when a premise is retracted, broken or contested. **[Accepted; premise rule proposed]**
- FR-13. Times MUST support uncertainty and precision: exact instant, day, month, season, year, ranges and approximations. Encoding is EDTF (ISO 8601-2). See the data model.
- FR-14. Evidence status MUST be computed from support and premises (§6.4). Users MUST NOT be able to set it directly.
- FR-15. Timelines MUST be renderable as multi-lane swimlanes (one lane per entity, lanes crossing at shared events), as a map (events with places) and as a connection graph (relationships). **[Accepted]**
- FR-16. Side-by-side cross-verification view: for any event, show every support statement grouped by stance, each with a live-resolved excerpt (trusted sources only, hidden while awaiting re-validation) or a link to the page or record.
- FR-17. Saved timelines MUST have stable public URLs and MUST be permalinkable to a specific `main` revision, so a citation does not drift.

**Contribution and review** (detail in `03-contribution-and-review.md`)
- FR-20. Every change MUST happen on a change request branch. There are no direct writes to `main`, including by administrators, except system importers and takedowns (FR-41).
- FR-21. A CR MUST pass automated validation before human review: referential integrity, required support, trusted-source pointers resolve and other links are well formed, premises exist, schema version, no-PII lint on user text (advisory).
- FR-22. Reviewers MUST be routed by scope. Ownership maps entities and timelines to reviewer groups, in the style of CODEOWNERS. **[Proposed; preferred direction]**
- FR-23. Merge requires N approvals from eligible reviewers who are not the author (N configurable per scope; default 1 for v1, 2 for locked or high-traffic scopes). **[Proposed]**
- FR-24. Conflicts MUST be shown cell by cell and resolved in the app before merge.
- FR-25. Moderators MAY lock a scope with a reason and expiry. Locked scopes reject new CRs except from moderators. Disputes MAY continue on a fork. **[Accepted]**
- FR-26. Each scope MUST have a talk page (threaded discussion), itself moderated.
- FR-27. Public forks MAY be created by eligible users. A fork can be merged into `main` through a CR, after deliberation. **[Accepted]**
- FR-28. Public page history MUST show a curated changelog per object: who (pseudonym), when, CR link, summary. It MUST NOT expose raw Dolt commit history. **[Accepted]**

**Local fork client** (ADR-0013)
- FR-50. Corroborate Local MUST be a separate artifact built from the shared domain library, running on 127.0.0.1 against a clone of the public snapshot remote. The server artifact MUST NOT contain any local mode, no-auth path or review-gate flag.
- FR-51. Local additions MUST carry `review_state = local` and MUST never render as reviewed.
- FR-52. "Propose upstream" MUST upload a change bundle that the server splits automatically into catalog proposals and scope-routed CRs, each CR blocked on the catalog proposals it cites, rebased onto current `main`.
- FR-53. The public snapshot remote MUST expose only squashed release commits, never raw history (D6).
- FR-54. Only a dedicated merge service MAY write `main`, enforced in the database (Dolt branch control); the api's DB user is limited to `cr/*` and `fork/*`.

**Accounts**
- FR-30. Registration with email verification. Login with a passkey (preferred), or password + TOTP. No phone numbers anywhere.
- FR-31. Public display uses a pseudonym. Email is never shown.
- FR-32. "Stay logged in" through the identity provider's remember-me and server-side refresh rotation. "Log out everywhere" MUST work.
- FR-33. Reading requires no account.

**Governance and legal**
- FR-40. Takedown process: legal requests (DMCA for any self-stored captures, court orders, privacy) are logged, acted on and published to a transparency report where lawful.
- FR-41. History rewrite on `main` is possible only for takedowns. It MUST be recorded in the transparency log (§9.5) with a public reason category.
- FR-42. Any self-stored media (if OD-4 permits) MUST be hash-matched against known-CSAM databases before any human sees it, with the legally required reporting path (18 U.S.C. 2258A). Non-negotiable.

### 4.2 Non-functional requirements

| ID | Category | Requirement |
|---|---|---|
| NFR-1 | Security | OWASP ASVS 4.0 Level 2 as the target baseline for the web app. Level 3 controls for authentication and session management. |
| NFR-2 | Security | No credential, token or session secret ever reaches browser JavaScript. Sessions are opaque HttpOnly `__Host-` cookies. |
| NFR-3 | Security | Every inbound request is stripped of client-supplied forwarding and identity headers at the edge. Identity headers are trusted only on the internal hop. |
| NFR-4 | Security | All components pinned to versions free of known critical or high CVEs at release. An automated CVE scan (Trivy/Grype) runs in CI and weekly on deployed images. |
| NFR-5 | Privacy | No third-party analytics, ad or tracking scripts. Access logs keep IPs at most 7 days (abuse handling), then truncate. No fingerprinting. |
| NFR-6 | Privacy | Contributor identities (email, IP) are held only by the self-hosted IdP and the edge logs, never in the data repo. Authors in Dolt are pseudonymous account IDs. |
| NFR-7 | Integrity | `main` heads are published to a signed, append-only transparency log. A rewrite is detectable by anyone holding an earlier head. |
| NFR-8 | Availability | Read paths are cacheable at the edge/CDN and survive backend outage in degraded mode (static snapshot of the last good `main`). Target 99.5% monthly for reads in v1. |
| NFR-9 | Performance | Timeline view for an entity with ≤2,000 events renders in ≤2 s p95 on a mid-range laptop. API p95 ≤300 ms for reads excluding live pointer resolution. |
| NFR-10 | Performance | Live pointer resolution is asynchronous. The page renders with page-level links first; excerpts fill in. |
| NFR-11 | Politeness | Fetchers obey each source's rate limits and robots rules (DOJ crawl-delay 10 s; EDGAR 10 req/s with a declared User-Agent; CourtListener 5/min, 125/day per token). Link checks are limited per domain and per account. |
| NFR-12 | Accessibility | WCAG 2.2 AA. Every visualisation has an equivalent accessible list or table view. |
| NFR-13 | Recoverability | Encrypted offsite backups (restic). RPO 24 h, RTO 8 h for v1. A quarterly restore drill. |
| NFR-14 | Auditability | An append-only audit log of every privileged action: merge, lock, takedown, role grant, catalog reject. |
| NFR-15 | Maintainability | The custom code surface is kept minimal. Identity, sessions, authorisation engine, TLS, WAF and storage versioning are all off-the-shelf. |
| NFR-16 | Portability | Everything runs under `docker compose` on one host for v1. No cloud-vendor-specific services are required. |

---

## 5. Architecture

### 5.1 Context (C4 level 1)

```
   Readers (no account) ──┐
   Contributors ──────────┼──▶  Corroborate  ──▶ Trusted sources (.gov)  [content, read-only, polite]
   Reviewers / Moderators ┘        │
                                   ├──▶ Other contributed links         [liveness check only]
                                   ├──▶ SMTP relay (verification mail)
                                   └──▶ Transparency log mirror (public)
```

### 5.2 Containers (C4 level 2)

```
Internet ─▶ [CDN/DDoS shield]* ─▶ Caddy (TLS, header hygiene, CSRF gate, routing, Coraza WAF*, CrowdSec bouncer*)
                                    │
             public read paths ─────┼──────────────▶ api (FastAPI)  ◀── internal net only
             /auth/* ───────────────┼──▶ Keycloak ──▶ Postgres (kc)
             /oauth2/*, write+acct ─┴──▶ oauth2-proxy ──▶ Valkey (sessions)
                                              └──▶ api (with X-Auth-Request-* headers)
             api ──▶ Dolt sql-server (graph + catalog, branches)
             api ──▶ OpenFGA ──▶ Postgres (fga)
             api ──▶ worker queue (Valkey streams) ──▶ workers: resolver and link check, validator,
                                                         status-recompute, importer
             web (static Vite/React build) served by nginx behind Caddy
             transparency-signer (cron) ──▶ public log
   * = phase 5 hardening; not in the bones.
```

| Container | Off-the-shelf? | Responsibility |
|---|---|---|
| Caddy | Yes | TLS, Host pinning, stripping spoofable headers, path-based auth routing, the CSRF method gate, security headers, proxying to the static SPA |
| Keycloak + Postgres | Yes | Accounts, registration, email verification, passkeys/TOTP, brute force, SSO session, refresh rotation |
| oauth2-proxy + Valkey | Yes | OIDC code+PKCE client (BFF), session cookie, server-side session store, token refresh |
| OpenFGA + Postgres | Yes | Relationship-based authorisation decisions |
| Dolt sql-server | Yes | Versioned SQL store: branches, merges, diffs, conflicts, history |
| api (FastAPI) | **Ours** | Domain logic, CR workflow, validation orchestration, authz checks, read models |
| workers | **Ours** | Trusted-source resolution and change detection, link checks, archive requests, status recompute, importers. The fetching worker is the only application component with outbound network access (design 04 §3.9) |
| web (React SPA) | **Ours** (on vis-timeline, MapLibre, Cytoscape.js) | UI |
| transparency-signer | Ours, small | Signs and publishes `main` heads |

### 5.3 Trust boundaries
- TB1. Internet ↔ Caddy. Everything is untrusted. Caddy rewrites forwarding headers and drops any inbound `X-Auth-Request-*`, `X-Forwarded-User`, `X-Forwarded-Email` and `Authorization` toward the app (except on `/auth/*` to Keycloak).
- TB2. Caddy/oauth2-proxy ↔ api. The api listens only on the `internal` docker network. Identity headers are accepted only on this hop.
- TB3. api ↔ data stores. Each store has its own credentials, least-privilege grants, and no published ports.
- TB4. fetching worker ↔ external addresses. One background worker fetches listed sources, pings other links and sends the archive request to the fixed host archive.org. It is the only application component with outbound network access; the api has none. Every request goes through one guarded function. Content from trusted-source hosts is still untrusted (parsers sandboxed, size and time limits); a ping reads no content (design 04 §3.9).

### 5.4 Request flows
- **Anonymous read** (planned). Browser → Caddy → api `GET /api/public/...` → Dolt `main` (or a cached read model) → response, cacheable.
- **Login.** Browser → `/oauth2/start` → Keycloak `/auth/...` (passkey/password+TOTP) → callback → oauth2-proxy sets the `__Host-` cookie, session in Valkey → redirect to the app.
- **Authenticated write.** Browser `POST /api/cr/...` with `X-Requested-With` and a matching `Origin` → Caddy method gate → oauth2-proxy validates the session (refreshing if needed) → api with `X-Auth-Request-User` → OpenFGA check → Dolt branch write → audit log.
- **Pointer resolve (trusted source).** The browser requests `GET /api/pointer/{id}/resolve` → api enqueues or reads the TTL cache → the fetching worker runs the source's adapter, which fetches live → the api returns the excerpt or page link plus a verification result. Nothing is persisted except the verification outcome (hash match yes/no, timestamp). For other sources the response is the link and locator.

### 5.5 Technology choices (summary; reasons in the ADRs)
Python 3.13 + FastAPI + Starlette ≥1.1.0, SQLAlchemy Core over the MySQL protocol to Dolt, Pydantic v2 schemas; Keycloak 26.6.x; oauth2-proxy (latest patched 7.15.x+); OpenFGA ≥1.18; Valkey 9; Postgres 17; Caddy 2.11+; Vite + React + TypeScript; vis-timeline, MapLibre GL, Cytoscape.js; pytest, Playwright; Trivy; restic; minisign or Sigstore (OD-9) for log signing.

---

## 6. Domain design (summary; full schema in `01-data-model.md`)

### 6.1 Core objects
Source → EvidenceItem → EvidenceVersion → Pointer → Statement → SupportLink → (Event | Relationship) ← Entity (via participants or relationship ends). Inference premises link Event/Relationship → Event/Relationship. Timelines are saved queries.

### 6.2 Identity of entities (OD-6)
Entities have a canonical record plus aliases (name variants, transliterations, misspellings in sources, tail numbers over time). Merges are CRs that redirect one ID to another (tombstone + `merged_into`). Splits are CRs that reassign participations. IDs are never reused.

### 6.3 Time
EDTF strings (e.g. `1999-03-12`, `1999-03`, `1999-21` for spring, `1999~` for approximate, `1999-03/1999-05` for an interval), plus computed `t_lo`/`t_hi` UTC bounds for indexing and ordering. Times stated in sources keep the source's timezone where known.

### 6.4 Evidence status (computed)
For an event or relationship X:
1. If X has a premise or a support pointer that is **broken** (source rejected, item withdrawn, pointer unresolvable after grace, or a cited trusted-source passage changed and not yet re-validated; a dead or flagged link outside the list does not break anything until a reviewer acts), status = **broken** (overrides everything else).
2. Else if X has ≥1 *contradicts* link from an approved item, status = **contested** (shown alongside the positive status).
3. Else if X has ≥2 *corroborates* links whose items are **provenance-independent** (no shared `derived_from` ancestor, different originating source), status = **corroborated**.
4. Else if X has ≥1 *corroborates* link, status = **documented**.
5. Else if X has premises, status = **inferred**.
6. Else X is invalid and cannot be merged (FR-11).

*Contextualises* links never change status. Independence is the core of "corroborated" and is why sources carry `derived_from` lineage (two news stories quoting the same 302 are one source, not two). **[Proposed; addresses OD-2, the verification signal.]**

### 6.5 Neutrality rules for user-authored text **[Proposed, OD-3]**
- Paraphrases describe what the source says ("the 302 states that…"), not what happened.
- No verdict fields, no "guilty", no characterisation of a person's conduct beyond the source's words.
- Allegations are typed as statements of a source. Facts such as a flight occurring are events. The UI never merges the two.

---

## 7. Interfaces

### 7.1 HTTP API (v1, JSON; outline, full OpenAPI generated by FastAPI)
Public (no auth; planned, the current edge requires authentication for all `/api/*`): `GET /api/public/entities/{id}`, `/entities?q=`, `/events/{id}`, `/timelines/{id}?rev=`, `/catalog/items/{id}`, `/catalog/items/{id}/usage`, `/objects/{id}/history`, `/pointer/{id}/resolve`, `/transparency/heads`.

Authenticated: `GET /api/me`; `POST /api/cr` (open a CR = branch); `PUT/POST/DELETE /api/cr/{id}/objects/...` (staged edits); `POST /api/cr/{id}/submit`; `POST /api/cr/{id}/reviews`; `POST /api/cr/{id}/merge`; `POST /api/catalog/proposals`; `POST /api/catalog/items/{id}/reviews`; `POST /api/catalog/items/{id}/flags`; `POST /api/flags/{id}/resolve`; `POST /api/forks`; `POST /api/scopes/{id}/lock`; `POST /api/talk/{scope}/posts`; `POST /api/reports` (abuse/privacy report).

Conventions: every mutating call requires `X-Requested-With: corroborate` and a same-origin `Origin`; optimistic concurrency through `If-Match` on object revisions; idempotency keys on creates; RFC 9457 problem+json errors.

### 7.2 Source adapters
Adapters for trusted-source hosts (DOJ, EDGAR, CourtListener, other `.gov`) read content: each implements `key()`, `locate(pointer)`, `fetch(version)`, `extract_text()`, `verify(pointer, version) -> {ok, changed, missing}`, and declares its rate policy. Registries outside `.gov`, Wayback and generic URLs are link formats: `key()` and `locate(pointer)` only, with no network access. See `02-evidence-pointers.md`.

---

## 8. Security (summary; full model in `04-security-and-threat-model.md`)
- Identity: Keycloak with only the needed features enabled; passkeys + TOTP; brute-force detection; no SMS.
- Sessions: oauth2-proxy BFF; `__Host-` cookie, Secure, HttpOnly, SameSite=Lax; Valkey store; 5-min access tokens; refresh rotation with reuse revocation.
- Authorisation: OpenFGA. Every write and privileged read calls `Check`. Caches off. Model in `05-authorization-model.md`.
- Edge: Host pinning, header stripping, a CSRF method gate, strict CSP (no inline script), HSTS preload, frame-ancestors none.
- Supply chain: pinned images, CVE scanning, dependency lockfiles with hashes, signed releases (later).
- Abuse: proof-of-work CAPTCHA (ALTCHA) on registration and catalog proposals; per-account rate limits; CrowdSec; moderator tooling.
- Contributor safety: pseudonyms, no emails in data, no IPs in data, optional Tor-friendly read access (OD-10).

---

## 9. Data management and operations (summary; full detail in `06-operations.md`)
- 9.1 Branch model: `main` (canonical); `cr/<ulid>` (one per CR, deleted after merge or close); `fork/<slug>` (long-lived public forks); `import/<source>` (system importers, auto-merged after validation).
- 9.2 Backups: nightly Dolt backup (`dolt backup sync`) plus restic of all volumes. Keycloak and OpenFGA Postgres dumps.
- 9.3 Read models: denormalised tables or materialised views rebuilt on merge to `main` for fast timeline queries. A static JSON snapshot serves degraded mode.
- 9.4 Takedown: `dolt filter-branch`-style rewrite of the affected rows on `main` and forks, a new head published with a takedown entry, old heads unpublished from the read path.
- 9.5 Transparency log: every merge to `main` appends `{seq, dolt_commit_hash, prev_hash, time, cr_id, kind}` to a log, signed and mirrored publicly (e.g. to a public git repo or Rekor). Rewrites appear as `kind: takedown` with a reason category.

---

## 10. Testing and verification strategy
- Unit tests for the domain rules: status computation, independence, EDTF bounds, premise propagation.
- Property tests for merge and conflict handling on Dolt branches.
- Security tests in CI: the spoofed identity header through the public edge MUST fail; CSRF without the header or Origin MUST fail; IDOR checks per endpoint (OpenFGA denials); session fixation and logout-everywhere.
- End-to-end (Playwright): register → verify email (Mailpit) → login → open CR → add event with pointer → review by a second user → merge → public view shows it.
- Adapter and link-format contract tests against recorded fixtures (no live calls in CI). A live canary job for the fetching adapters runs nightly.
- Tests for the trusted-list matching rules, that no content is read for a URL outside the list, change detection and re-validation, and address-guard tests for the shared outbound-request function, and a test that no other code path makes outbound requests.
- Pre-launch: an external pen test (OD-11), plus ZAP baseline in CI.

---

## 11. Delivery plan (phased)

| Phase | Scope | Exit criteria |
|---|---|---|
| **M0 Bones** (in progress 2026-12-18) | Compose stack: Caddy, Keycloak, oauth2-proxy, Valkey, FastAPI `/api/me`, SPA placeholder, Mailpit | Login, logout and spoofed-header test pass; maintainer review |
| **M1 Catalog + pointers** | Dolt, schema v1, DOJ metadata importer, DOJ, EDGAR and CourtListener adapters, trusted-source list and change detection, link formats (non-`.gov` registries, Wayback), extractor containment, link rules and guarded liveness check, catalog proposal and review, flags, OpenFGA model v1 | An item can be proposed, reviewed and flagged; a trusted-source pointer resolves live (DOJ where OD-13 permits) and a changed passage returns it to review |
| **M2 Graph read** | Entities, events, relationships, statements; computed status; timeline swimlanes; cross-verification view | Seeded test graph renders; status rules covered by tests |
| **M3 Contribution workflow** | CR branches, validation CI, review routing, merge, conflict UI, history, talk pages, locks | Two-user E2E merge; lock enforcement |
| **M4 Layers + forks** | Map, graph view, forks, fork-to-main CR, entity merge/split | Fork round-trip E2E |
| **M4b Local client** | `local` profile, snapshot publisher, change-bundle format, splitter, device-code login | A local fork with new evidence round-trips into blocked catalog proposals + CRs |
| **M5 Hardening + private beta** | WAF, CrowdSec, CDN, transparency log, backups and restore drill, CVE pipeline, ALTCHA, pen test, legal pages | Security checklist signed; restore drill passed |
| **M6 Public launch** | Only after OD-8 (legal review) is closed | — |

---

## 12. Risks

| ID | Risk | L | I | Mitigation |
|---|---|---|---|---|
| R1 | Defamation exposure from user-authored text | M | H | Neutrality rules, review gate, statement/event separation, takedown process, legal review before launch (OD-8) |
| R2 | Victim identification via user text or via a source that DOJ later redacts | M | H | Catalog and graph review check for it; a pointer to a withdrawn item auto-breaks; fast takedown path |
| R3 | DOJ URL churn or re-uploads break pointers | H | M | EFTA ID as the key; hash pinning; link checks; "source changed" UI |
| R4 | CourtListener rate limits block live display | M | M | OD-5: server-side TTL cache, per-deployment token, prefetch at review time |
| R5 | Targeted DDoS and harassment of maintainers | H | M | CDN shield; CrowdSec; operational security for the maintainer |
| R6 | Brigading of reviews and edit wars | M | M | Reviewer eligibility thresholds, locks, forks as a release valve, audit log |
| R7 | Poisoned or forged evidence (fake "court filing" sites) | M | H | Catalog provenance review, `derived_from` lineage, source rejection with impact analysis |
| R8 | Off-the-shelf component CVE | H | H | Pinning, scanning, minimal enabled features, rapid patch runbook |
| R9 | Operator capture (one admin rewrites history) | L | H | Transparency log; takedowns published; two-person rule for rewrites (proposed) |
| R10 | Dolt maturity or performance at scale | M | M | Read models; benchmark in M1 (millions of rows); exit plan = Postgres + temporal tables + an app-level branch model |
| R12 | A page outside the trusted list changes after approval, or a trusted site is altered before the first read, and nothing detects it | H | M | Flags and re-review (FR-9), liveness check, reviewer approval of the exact version, earlier archive copies for comparison |

---

## 13. Open decisions
Tracked in `OPEN-DECISIONS.md` (OD-1 … OD-24). Each entry names the milestone that cannot finish without it.

## 14. Traceability (initial requirements → design)

Each initial requirement theme maps to the design elements that address it.

| Requirement | Design |
|---|---|
| Silos | Source adapters and link formats for external records (§7.2), catalog (FR-1..9) |
| Lost work | Permanent IDs, CRs, history, permalinks to a revision (FR-17, FR-28) |
| Rigid wiki | Event-centric temporal graph, swimlanes crossing (FR-10..15) |
| Receipts first | Statement + stance support links, cross-verification view (FR-16), status (§6.4), flags (FR-9) |
| Forkable timelines | Forks (FR-27), saved timelines (FR-17) |
| Guardrails | FR-11 support required, pointers (ADR-0001/0002), review (FR-20..25). Community upvotes are replaced by structural status and review (D4/D5, OD-2) |
