# ADR-0011: OpenFGA for authorisation

- Status: Proposed
- Date: 2026-12-18

## Context
Permissions are relationship-shaped (owners of a person's timeline, reviewer pools, fork maintainers, locks).

## Decision
OpenFGA ≥1.18, caches off, Postgres store. The api calls Check on every protected action; merge-quorum rules live in the api with tests.

## Consequences
One more service. A 2026 CVE history around caching, hence caches off.

## Alternatives considered
Hand-written RBAC in the api (rejected: drift, untested). Keycloak Authorization Services (rejected: CVE-2026-9800 and coupling).
