# ADR-0006: Separate code repo and data; app-managed data

- Status: Accepted
- Date: 2026-12-18

## Context
The code should be public on GitHub without the data inheriting GitHub's takedown exposure, and contributors should never touch git.

## Decision
The code lives in this repo (public). The data lives in Dolt, managed only by the app, with private raw history and a curated public changelog. The schema and validator live in the code repo, and the data declares its schema version.

## Consequences
Clean licensing split (OD-12). Operator trust is mitigated by the transparency log (NFR-7).

## Alternatives considered
Nested git submodule (rejected: pins and publishes the data URL). Public data repo (rejected: history permanence and pseudonymity).
