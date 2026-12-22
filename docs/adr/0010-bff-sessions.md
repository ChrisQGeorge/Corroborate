# ADR-0010: BFF sessions via oauth2-proxy + Valkey

- Status: Proposed (approach accepted)
- Date: 2026-12-18

## Context
Session handling is to be off-the-shelf rather than hand-built. Tokens in browser JS are an XSS liability.

## Decision
oauth2-proxy performs OIDC code+PKCE with Keycloak and keeps tokens in Valkey; the browser holds only a `__Host-` HttpOnly SameSite=Lax cookie. Caddy routes only write and account paths through it, with no skip-auth rules (target design; the current edge sends all of `/api/*` through it, since no public read API exists yet). The api trusts identity headers only from that internal hop.

## Consequences
No custom session code. A single critical invariant (header trust) is enforced by the network and tested in CI.

## Alternatives considered
Authlib in FastAPI (more custom code). Tokens in SPA memory (XSS exposure). Pomerium (heavier).
