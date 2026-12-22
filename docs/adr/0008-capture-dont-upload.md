# ADR-0008: Capture, don't upload; no offline sources

- Status: Accepted
- Date: 2026-12-18

## Context
A bare uploaded file cannot be verified, and file hosting brings CSAM, DMCA and privacy duties.

## Decision
Contributors submit URLs only. The system captures via the Internet Archive (preferred) and records a hash. Offline or unpublished material is not accepted until it has been published publicly (e.g. via FOIA reading rooms or MuckRock).

## Consequences
No user-upload abuse path. Some legitimate items become page-level only. Self-storage remains OD-4 and triggers FR-42 if ever enabled.

## Alternatives considered
Blanket uploads (rejected). Citation-only offline entries (rejected).
