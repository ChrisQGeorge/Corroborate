# ADR-0003: Source redaction is the publisher's responsibility

- Status: Accepted
- Date: 2026-12-18

## Context
A victim-name screening list would itself publish victims' names in an open-source repo (and hashes are reversible by dictionary). AI screening is unreliable and implies a duty Corroborate cannot fulfil.

## Decision
Corroborate does not screen or redact source documents. Human review applies to user-authored content: paraphrases, descriptions, talk posts, proposed items. Pointers to items the source withdraws break by design and are never restored.

## Consequences
Clear responsibility line. Requires fast takedown for user-authored violations and a reviewer checklist.

## Alternatives considered
Name list (rejected: publishes names). ML screening (rejected).
