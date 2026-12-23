# ADR-0008: Submit links, don't upload; no offline sources

- Status: Accepted (the capture step is superseded by ADR-0014)
- Date: 2026-12-18, amended 2026-12-22

## Context
A bare uploaded file cannot be verified, and file hosting brings CSAM, DMCA and privacy duties.

## Decision
Contributors submit URLs only. Offline or unpublished material is not accepted until it has been published publicly (e.g. via FOIA reading rooms or MuckRock).

Amended 2026-12-22: the system no longer captures a submitted URL or records a hash of it. It reads source content only from trusted sources (ADR-0014). It asks the Internet Archive to save a copy on submission, best effort, without reading or hashing the result and without blocking the submission. Before 2026-12-22 this record required a capture through the Internet Archive.

## Consequences
No user-upload abuse path. Items outside the trusted-source list are page-level links that people verify. An archive link is optional: it comes from the save request or from a person. Self-storage (OD-4) is closed as "never".

## Alternatives considered
Blanket uploads (rejected). Citation-only offline entries (rejected). Capture by the server (superseded by ADR-0014).
