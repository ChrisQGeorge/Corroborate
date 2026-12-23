# ADR-0001: No document storage; pointers, not copies

- Status: Accepted
- Date: 2026-12-18

## Context
Hosting the DOJ/Epstein files makes Corroborate a redistributor: it takes on redaction liability, storage cost, takedown exposure, and a target for victim-identification abuse.

## Decision
Corroborate stores relationships and references only: document keys, locators, anchors and content hashes. Source text is resolved live at view time and never persisted. Since 2026-12-22 content is read only from trusted sources (ADR-0014): anchors and content hashes exist for items on listed hosts only, and other sources are links.

## Consequences
Source corrections and withdrawals propagate automatically. A fabricated quote cannot be displayed as source text. In exchange, live display depends on source availability and rate limits (OD-5), and DOJ needs a fallback (ADR-0002).

## Alternatives considered
Mirror the corpus (rejected: liability and the redaction duty). Store excerpts (rejected: redistribution, stale copies).
