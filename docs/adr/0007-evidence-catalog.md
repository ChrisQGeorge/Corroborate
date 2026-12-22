# ADR-0007: Evidence catalog gates citation; provenance review; after-the-fact rejection

- Status: Accepted
- Date: 2026-12-18

## Context
Timelines must cite only evidence whose provenance has been checked, and source trust needs to stay a human judgement that can be revised.

## Decision
A separate catalog with its own reviewer pool. DOJ items are imported by default. Anyone may propose items. Review checks accuracy, tags, primary source, trustworthy public publication and rule violations, not relevance. Rejecting a source or item cascades its dependants to re-review.

## Consequences
Two review pipelines. Usage tracking doubles as impact analysis.

## Alternatives considered
Fixed source allowlist (rejected: source trust is decided by reviewer judgement). Free citation of any URL (rejected).
