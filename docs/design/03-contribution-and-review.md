# 03 — Contribution, review and moderation

- Status: Draft v0.1
- Date: 2026-12-18
- Parent: SDD D4–D6, D9, D11, D15, FR-9, FR-20..28
- Revised: 2026-12-22 (ADR-0014)

## Purpose and scope

This document defines how data is contributed, validated, reviewed, merged and moderated, including catalog review, locks, talk pages, forks, entity merges and splits, and abuse handling.

## Requirements

The workflow serves the following requirements, defined in the SDD: D4, D5, D6, D9, D11, D15, FR-5, FR-7, FR-9 and FR-20 to FR-28.

## 1. Model in one paragraph
All edits happen on a **change request (CR)**, which is a Dolt branch created from `main`. The contributor edits through the app UI. Automated validation runs on every save. When submitted, the CR is routed to reviewers by the scopes it touches. Approval is followed by a merge into `main` (Dolt three-way merge, row/cell level). Nobody runs git; nobody sees raw commit history. The public sees a curated changelog per object. [Accepted]

## 2. Roles

| Role | How obtained | Can |
|---|---|---|
| Reader | anyone | read `main`, forks, history, talk |
| Contributor | verified account | open CRs, propose catalog items, post on talk |
| Catalog reviewer | granted by moderators (or by meeting thresholds, OD-2) | review sources and evidence items |
| Graph reviewer | granted per scope group | review CRs touching their scopes |
| Moderator | granted by admins | lock scopes, hide talk posts, grant reviewer roles, resolve reports |
| Admin | operators | system configuration; takedowns (two-person rule, proposed) |

Catalog and graph reviewers are separate pools: provenance and reasoning are different skills [Proposed]. A person can hold both roles.

## 3. CR state machine

```
draft ──submit──▶ submitted ──(validation fails)──▶ draft
                     │
                     ├─request_changes──▶ changes_requested ──push──▶ submitted
                     ├─approve (N reached, no blocking reviews)──▶ approved ──merge──▶ merged
                     └─close (author/moderator, with reason)──▶ closed
approved ──(main moved, conflict)──▶ draft (conflicts must be resolved)
```
- A new push after approval resets approvals (stale-review dismissal).
- Authors cannot approve their own CR. Reviewers who co-authored commits in the CR cannot approve it.
- Merge is performed by the system when the conditions hold. There is no "force merge"; moderators can only close.

## 4. Automated validation (the CI of the data)
On every push and before merge, a validation run against the CR head:
1. Schema version matches `main`.
2. Invariants I1–I8 from `01-data-model.md`.
3. Every new or changed trusted-source pointer resolves (or is marked as an accepted page-level pointer). Other pointers are well-formed links; no content is read, and a dead or unknown link is a warning to reviewers, not a failure.
4. Premise DAG has no cycles; impact preview: which statuses would change on merge.
5. Diff size limits (soft): >200 changed rows requires a moderator to acknowledge (anti-vandalism, anti-dump).
6. Advisory lints: PII patterns, non-neutral wording (a word list of verdict terms such as "guilty", "trafficked", "abused" in *paraphrase* fields → reviewer attention, not a block).

Validation results are shown to reviewers. Human review is about judgement, not typos.

## 5. Review routing
The scopes a CR touches are derived from the changed rows (entities, events → participants, relationships → both ends, timelines, catalog items). `scope_owner` maps scopes to reviewer groups. The CR requires approval from at least one eligible reviewer of **each** touched group with an owner, else from the general graph-reviewer pool. N approvals per scope: default 1; 2 for scopes flagged `high_traffic` or recently locked.

## 6. Review checklist (graph)
- Does each support link's statement actually say what the paraphrase claims? (Open the pointer.)
- Is the stance right (corroborates / contradicts / contextualises)?
- Is the event time and precision faithful to the sources (no false precision)?
- For inferences: do the premises, with the stated reasoning, support the conclusion? Same bar as evidence [Accepted].
- Neutral wording; no verdicts; no amplification of private persons beyond what the source states.

## 7. Catalog review
For an item outside the trusted-source list the reviewer opens the link: the application has not read it (ADR-0014). For a trusted-source item the reviewer confirms the exact version being pinned, and is offered a link to an earlier Wayback copy for comparison. An approved item whose cited passage changes is shown as "source changed, awaiting re-validation"; its dependants follow the cascade below until a reviewer approves a new pin or rejects it (design 02 §6). State machine: `proposed → approved | changes_requested | rejected`, and `approved → rejected` (after-the-fact rejection, D11). The checklist is in data model `catalog_review.checklist`. Rejection after approval triggers **impact analysis**: every dependent statement, event, relationship and inference gets status `broken` and enters the re-review queue for its scope [Accepted].

## 8. Locks, talk pages, forks
- **Lock** a scope (entity, timeline, catalog item): reason and expiry required, visible on the page. Locked scopes refuse CRs from non-moderators; open CRs touching them are frozen [Accepted].
- **Talk page** per scope: threaded, moderated (hide with reason; hidden posts remain visible to moderators).
- **Forks** are public, named, long-lived branches with their own maintainers (an OpenFGA group). Readers can view a fork's timelines. A fork-to-main merge is an ordinary CR, but large: routed to every touched scope, with a minimum deliberation window (proposed 7 days) [Accepted; 7-day window proposed].

## 9. Entity merges and splits (the hardest data problem, OD-6)
- **Merge** A into B: a CR that sets `A.merged_into = B` and rewrites participations and relationships to B. Requires reviewers from both scopes. Old A URLs redirect.
- **Split**: a CR that creates C and moves specific participations from A to C, with a rationale. Requires A's reviewers.
- Cross-fork identity: forks share IDs from their common ancestor; entities created independently on two forks are reconciled at fork-to-main merge (a duplicate-candidate report by alias similarity is offered to reviewers).

## 10. Abuse and escalation
Report → moderator queue (SLA targets in operations). Categories: privacy (doxxing, victim identification), defamation, copyright, CSAM (immediate takedown + legal reporting path), spam, harassment. Repeat offenders: rate limits → contributor suspension (Keycloak disable) → ban. Every moderator action goes to the audit log.

## 11. Flags on approved items
The application cannot tell whether a page supports a claim, and outside the trusted-source list it does not read the page at all, so readers report it (FR-9).
- Any account can flag an approved item. [Accepted]
- Reason codes: link does not support the claim · dead · malicious · other. [Proposed]
- Flags are limited per account and per item: one open flag per account per item. [Proposed]
- When open flags from enough distinct accounts reach a threshold, the item returns to the review queue and is shown as under re-review. It is not rejected or removed automatically. A moderator can act on a single flag, and a malicious-link flag is shown to moderators at once. The threshold value is configuration. [Proposed]
- Neither the account that raised a flag nor the author of the item can resolve it. [Proposed]
- A reviewer upholds the flag, which rejects the item with the cascade of §7, or dismisses it with a reason. [Proposed]

## Open issues

- OD-2: eligibility for reviewer roles, including grants by threshold (§2).
- OD-6: who may merge or split entities, and alias policy (§9).
