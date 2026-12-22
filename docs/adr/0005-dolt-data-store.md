# ADR-0005: Dolt as the versioned data store; one shared database; ownership routing

- Status: Proposed (preferred direction)
- Date: 2026-12-18

## Context
The git-style workflow (D6) needs branches, row-level diffs, merges and history, while the app needs SQL queries. Per-person repos would duplicate shared events and turn timeline crossings into cross-repo references.

## Decision
Use Dolt sql-server. One database; CRs are branches; scoping happens through scope_owner routing to reviewer groups. Workflow state (CRs, reviews, locks) lives outside the versioned data.

## Consequences
Native diff and merge with cell-level conflicts, no hand-rolled history. Dolt maturity and performance must be benchmarked in M1 (R10). Exit plan: Postgres with an app-level branch model.

## Alternatives considered
libgit2 over one file per record (no query layer). Postgres + temporal tables (no merge semantics). Per-person repos (rejected above).
