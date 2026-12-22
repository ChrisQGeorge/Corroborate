# ADR-0012: Python/FastAPI backend, static React SPA, no Next.js

- Status: Accepted (backend), Proposed (SPA)
- Date: 2026-12-18

## Context
Python gives the maintainer the fastest development speed. React Server Components had a year of critical CVEs (React2Shell, 2026 DoS batches, a November typed-array RCE).

## Decision
FastAPI on Starlette ≥1.1.0 with TrustedHostMiddleware. A Vite + React + TypeScript static SPA served by nginx behind the Caddy edge. Visualisation with vis-timeline, MapLibre and Cytoscape.js.

## Consequences
No server-side React surface; SEO for public pages needs pre-rendered static snapshots (M5).

## Alternatives considered
Go backend (rejected: speed of development). Next.js (rejected: RSC CVE history).
