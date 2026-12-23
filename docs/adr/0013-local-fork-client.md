# ADR-0013: Local fork client ("Corroborate Local") with automatic upstream proposals

- Status: Proposed (capability accepted; design shape not yet agreed)
- Date: 2026-12-18

## Context
Researchers want to work on their own fork locally: add their own evidence without waiting for approval, and have every required approval request created automatically when they try to merge into the public instance. Raw server history is private (D6), so a local clone can't simply be a full `dolt clone` of the server.

## Decision
1. **Shared library, two separate artifacts. There is no mode switch.** The domain code (schema, validator, status rules, EDTF, pointer adapters) is a shared package. The **server image** contains no no-auth code path, no gate-off flag and no local-mode entrypoint. Review gates are not configuration the server reads; they are the only write path that exists. **Corroborate Local** is a separate image/binary (Dolt + a local API + web, bound to 127.0.0.1, single user) built from the same library, and is never deployed on the server.
2. **Public snapshot remote.** The server publishes a read-only Dolt remote of `main` as **squashed release snapshots** (one commit per release, e.g. nightly, authored by `corroborate-release`, curated changelog attached). This exposes the data that is already public, and none of the private commit-level history. The local client clones and pulls this remote.
3. **Local state is unreviewed by construction.** Locally added sources and evidence items get `review_state = 'local'`. Local events and relationships are computed with status *documented-locally*, rendered distinctly, and never displayed as reviewed.
4. **Propose upstream.** "Merge my fork" in the client: (a) computes the diff from the snapshot base to the local head; (b) logs in to the server (device-code OIDC flow against Keycloak, so there's no password in the client); (c) uploads a change bundle (`dolt` patch/diff format plus base snapshot ID); (d) the server **splits it automatically** into one catalog proposal per new source or evidence item (each goes through catalog review) and one or more graph CRs per touched scope, each **blocked on** the catalog proposals it cites; (e) the server rebases the bundle from the snapshot base onto current `main` (three-way merge); conflicts come back to the client to resolve locally.
5. **Same rules upstream.** Nothing local bypasses review: offline evidence and file uploads stay impossible upstream (D10), because catalog proposals must still be public URLs. The server reads their content only when the host is on the trusted-source list (ADR-0014).

## Defence in depth: the server never trusts any client
- The server treats every bundle as hostile input. A modified local client can't do more than any anonymous attacker: everything it sends becomes *proposals*, re-validated server-side and routed to human review.
- **Database-level branch control.** Dolt's `dolt_branch_control` permissions: the api's SQL user may write only `cr/*` and `fork/*` branches. Only a separate merge-service user may write `main`, and that service merges only CRs whose approvals it re-checks against OpenFGA and the review table itself. Even a fully compromised api cannot write `main`.
- A CI test asserts that the server image contains no local entrypoint or gate flag, and that the api's DB user gets a permission error writing `main`.

## Consequences
- Researchers get a fast, private sandbox. The public record keeps one review bar.
- Requires: a snapshot publisher job, a bundle format with a schema version, a splitter that maps rows → proposals/CRs with dependencies, and device-code login. Ships in a new phase **M4b**, after forks (M4).
- Local Dolt databases are the user's own; the project does not sync them back. Their private work never leaves their machine until they propose.

## Alternatives considered
- **A runtime "local mode" on the server** (an earlier form of this design): rejected, because it leaves the server a single exploit away from writing unreviewed data.
- **Full self-hosted instances that federate** (every server is a peer): heavier, splits moderation and identity across operators, and invites hostile forks posing as "Corroborate". Kept possible because the server profile is just compose (anyone *can* self-host), but federation is not designed for.
- **Full `dolt clone` of the server**: exposes the private raw history (rejected by D6).
- **Browser-only local mode** (IndexedDB): no real versioning, hard to merge.
