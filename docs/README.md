# Corroborate design documentation

Status: DRAFT v0.1, 2026-12-18. Overall scope is not signed off; each ADR and decision carries its own status.

## Design documents

Recommended reading order:

1. [Software design document](design/00-SDD.md): the master document (scope, requirements, architecture, phases, risks, traceability).
2. [Open decisions](design/OPEN-DECISIONS.md): questions awaiting a decision, with defaults.
3. [Data model](design/01-data-model.md): schema, invariants, read models.
4. [Evidence pointers](design/02-evidence-pointers.md): how citations point into sources without storing them; which content is read; link checks.
5. [Contribution and review](design/03-contribution-and-review.md): change request state machine, validation, routing, locks, forks, merges.
6. [Security and threat model](design/04-security-and-threat-model.md): controls per layer, STRIDE, abuse cases, CI security gates, with 2026 CVE reasoning.
7. [Authorization model](design/05-authorization-model.md): the OpenFGA model.
8. [Operations](design/06-operations.md): deployment, backups, transparency log, takedown runbook, image pins.
9. [CI/CD pipeline](design/07-ci-cd-pipeline.md): proposed dev → staging → prod pipeline (jobs, registry, secrets, hosting options with costs, hardening checklist, open questions).
10. [AI-code risks](design/08-ai-code-risks.md): failure-mode catalogue and guard map.

## Decision records

One architecture decision record per decision, each with status and date.

| ADR | Decision |
|---|---|
| [ADR-0001](adr/0001-no-document-storage.md) | No document storage; pointers, not copies |
| [ADR-0002](adr/0002-layered-pointer.md) | Layered pointer: key + locator + anchor + pin |
| [ADR-0003](adr/0003-redaction-is-the-publishers-job.md) | Source redaction is the publisher's responsibility |
| [ADR-0004](adr/0004-peer-reviewed-change-requests.md) | Peer-reviewed change requests; same bar for evidence and inference; locks and forks |
| [ADR-0005](adr/0005-dolt-data-store.md) | Dolt as the versioned data store; one shared database; ownership routing |
| [ADR-0006](adr/0006-code-data-split.md) | Separate code repo and data; app-managed data |
| [ADR-0007](adr/0007-evidence-catalog.md) | Evidence catalog gates citation; provenance review; after-the-fact rejection |
| [ADR-0008](adr/0008-capture-dont-upload.md) | Submit links, don't upload; no offline sources |
| [ADR-0009](adr/0009-keycloak.md) | Keycloak as the identity provider |
| [ADR-0010](adr/0010-bff-sessions.md) | BFF sessions via oauth2-proxy + Valkey |
| [ADR-0011](adr/0011-openfga.md) | OpenFGA for authorisation |
| [ADR-0012](adr/0012-fastapi-and-static-spa.md) | Python/FastAPI backend, static React SPA, no Next.js |
| [ADR-0013](adr/0013-local-fork-client.md) | Local fork client ("Corroborate Local") with automatic upstream proposals |
| [ADR-0014](adr/0014-trusted-source-content.md) | Read source content only from trusted sources |

## Security and operations

- [Security policy](../SECURITY.md): how to report a vulnerability.
- [Incident response](runbooks/incident-response.md)
- [Secret rotation](runbooks/secret-rotation.md)
- [Release signing](runbooks/release-signing.md)

## Working with the code

- [Testing](testing.md): how to run the tests.
- [Implementation notes](implementation-notes.md): wiring decisions and deviations from the design.
- [Environments](environments.md): dev, staging and prod setup.
