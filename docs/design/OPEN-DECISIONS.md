# Open issues register

Open design decisions. **Milestone** is the delivery phase (SDD §11) that cannot finish without the decision. **Default** is what gets built if no decision is made, chosen to be reversible.

Identifiers are stable; the sequence may have gaps.

| ID | Question | Options | Recommendation | Status | Milestone | Default |
|---|---|---|---|---|---|---|
| OD-1 | Pointer anchor for trusted-source text (esp. DOJ) | A page-level only · B offsets into the project's own extraction · C hashed quote shingles · D short quote (≤64 chars of source text) | **C**, with A as fallback. D only if storing a few words of source text is acceptable. | Open | M1 | A |
| OD-2 | Verification signal and reviewer eligibility | Votes · structural status (SDD §6.4: independence-based) · reputation thresholds for reviewer roles | Structural status as the only displayed signal. Reviewer roles granted by moderators in v1; thresholds later. | Open | M2 | structural |
| OD-3 | Defamation and neutrality posture | Neutrality rules (SDD §6.5), private-person display rules (data model §6), statement/event separation | Adopt all three, then get legal review (OD-8). | Open | M3 | adopt |
| OD-4 | Self-storing copies of submitted pages | Never · yes with hashing + CSAM matching + DMCA agent | **Never**: the application stores no copy of a submitted page (ADR-0014). | Closed: never (2026-12-22) | M1 | never |
| OD-5 | Cache of live-resolved trusted-source text | None (live only) · in-memory TTL ≤24 h · persistent | In-memory TTL 24 h, not written to disk. Open point: whether this counts as storage. Sources outside the trusted list have no text to cache (ADR-0014). | Open | M1 | TTL 24 h |
| OD-6 | Entity identity: who may merge or split, and alias policy | Scope reviewers of both entities · moderators only | Reviewers of both scopes + 1 moderator for merges of public figures | Open | M4 | moderators |
| OD-8 | Legal review before launch (defamation, Section 230 posture, DMCA agent, CSAM reporting readiness, privacy policy) | Clinic or pro-bono (e.g. a media-law clinic) · paid counsel · none | A media-law clinic or a press-freedom organisation's legal help | Open | M6 | — |
| OD-9 | Transparency-log signing | minisign key + public git mirror · Sigstore/Rekor | minisign + a public git mirror (simple, no dependency) | Open | M5 | minisign |
| OD-10 | Tor and anonymity for contributors | Allow reads only · allow reads+writes with extra friction · block | Reads yes; writes with PoW + review throttle | Open | M5 | reads only |
| OD-11 | External pen test before public launch | Yes (paid, or community bug bounty) · no | Yes, at least a focused auth/session/authz test | Open | M6 | — |
| OD-12 | Licences | Code: MIT · Apache-2.0 · AGPL-3.0. Data: CC BY-SA 4.0 · ODbL | Code AGPL-3.0 (keeps hosted forks open); data CC BY-SA 4.0 (or ODbL if the project ever ingests OpenCorporates data, which is share-alike ODbL) | Open | M5 | — |
| OD-13 | DOJ fetch path through the age gate | Server-side fetch that sets the age-confirmation cookie as a normal visitor would · browser-side fetch (CORS unverified). An archive.org mirror is outside the trusted-source list (ADR-0014) | Server-side fetch that behaves like a polite visitor (crawl-delay 10 s), confirmed acceptable under DOJ terms before use | Open | M1 | page links only |
| OD-14 | Pending-FOIA tracking ("known but not yet public" leads) | Yes, as MuckRock links · no | Yes, as a lead list outside the evidence graph (not citable) | Open | later | no |
| OD-15 | Local fork client vs full self-hosting (ADR-0013) | Local client profile + public squashed snapshot remote · federated self-hosted instances · both | Local client first (M4b). Self-hosting stays *possible* (it's just compose) but federation isn't designed for. Snapshot cadence: nightly. | Open | M4b | local client |
| OD-16 | Hosting target for staging and prod (see `07-ci-cd-pipeline.md` §9, §13) | Two small VPSs + compose · ephemeral staging · small k8s · managed containers | Two VPSs with compose (the compose file is already the deployment unit); provider and region are still to be chosen | Open | M6 | — |
| OD-17 | Container registry and image signing | GHCR · Docker Hub · self-hosted · cloud registry; cosign keyless + SBOM now or later | GHCR private package; cosign keyless and SBOM before the first prod deploy | Open | M6 | GHCR |
| OD-18 | Repo visibility, and the prod approval gate | Public (unlocks Environment required reviewers, free Actions minutes) · private + PR-review gate on `main` · Enterprise plan | The repository is public, which makes Environment required reviewers available (GitHub does not offer them on private repos on Free/Pro/Team; GitHub docs, 2026-12-21). Decide the approval gate together with OD-12. | Visibility decided (public); approval gate open | M6 | PR gate |
| OD-19 | Domains for staging and prod; who holds prod access and approves promotions | — | A staging subdomain of the prod domain; a second approver if one exists | Open | M6 | — |
| OD-20 | Staging lifetime | Always-on · ephemeral per release | Always-on while it is one small VPS | Open | M6 | always-on |
| OD-21 | Branching for promotion | Long-lived `staging` branch (workflows assume it; the branch exists) · tag-based promotion from `main` | Tag-based is simpler; the branch matches the "push to prod branch" model | Open | M6 | `staging` branch |
| OD-22 | Pipeline and hosting budget | — | Rough option-A estimate $10–50/month plus a domain (unverified) | Open | M6 | none spent |
| OD-23 | Whether the application itself asks archive.org (a fixed host) for a copy of a submitted page | No: offer a "save to Wayback" link that the user's own browser opens · yes: the server requests a copy and records only the archive URL | A saved copy is also a comparison baseline after a source changes, which strengthens the case for yes. | Open | M1 | no |
| OD-24 | Which hosts outside `.gov` join the trusted-source list | none · CourtListener first · further hosts one at a time | Consider CourtListener first; it has a text field and tight rate limits. | Open | M1 | `.gov` only |
