# 07 — CI/CD pipeline: dev → staging → prod

Status: **PROPOSED**. Apart from repository visibility (public), nothing in this document is decided, and nothing is deployed.
Date: 2026-12-21
Parent: `06-operations.md` §1–2, `04-security-and-threat-model.md` §3, §6

## Purpose and scope

This document proposes the pipeline that takes a change from review to production. It covers the production release process with automated testing and hardening checks (for example, that `sslRequired` in Keycloak and the security headers in the Caddyfile are set correctly), the changes the application needs for production, and automated CVE detection with mitigation suggestions in CI/CD. Open choices are in §13 and registered as OD-16 to OD-22 in `OPEN-DECISIONS.md` (§13 is the detailed question list; the register groups those questions).

## Requirements

NFR-16 (see `00-SDD.md`).

**Sources and confidence.** Statements about the repository were checked against its files on 2026-12-21. Prices and platform rules come from the sources linked in §14. Anything marked **(est.)** is an estimate: no primary price page could be read, so it is an order of magnitude only and must be re-checked before committing money.

## 1. Promotion model

A push to the production branch first deploys to a staging environment, runs the application and tests it there, and publishes to production only after those tests succeed.

The pipeline promotes the **same image digest** that passed on staging and does not rebuild for production. A rebuild yields a different artifact from the one tested, even from the same commit (base-image drift, unpinned installs). This is the main gap between the model and the current repository (§4).

## 2. Branch flow

```
ai-assisted ──(reviewed merge)──▶ dev ──▶ staging ──▶ main
  AI-assisted            integration      deploys to   promotes to
  contributions          branch           staging env  prod env
```

- `ai-assisted`: the published branch for AI-assisted contributions. Nothing deploys from it. It reaches `dev` only through a reviewed merge, so AI output always passes a human before it enters the promotion path.
- `dev`: reviewed code. `ci.yml` and `static.yml` run on pushes here. This is the base for pull requests.
- `staging`: pushing here deploys to the staging environment and runs the full suite against it (§5).
- `main`: production. Reached only by a fast-forward from a `staging` commit that is green. The prod job promotes the staging digest.

The `staging` branch exists, and `ci.yml`, `static.yml` and `edge.yml` list it as a trigger. Open question Q8 (§13) is whether to keep a long-lived `staging` branch or to promote by tag, which is simpler and avoids branch drift.

**Alternative, tag-based:** `main` is the only long-lived branch; `vX.Y.Z-rc.N` tags deploy to staging, and the same tag without `-rc` promotes to prod. It has fewer branches to keep in sync. It is a larger change from the branch-promotion model in §1.

## 3. Jobs

| # | Job | Trigger | Exists today? | Notes |
|---|---|---|---|---|
| 1 | `unit` (api, web) | every PR and push | **Yes**: `ci.yml` jobs `api`, `web` (`make test-api`, `make test-web`) | api: `docker build --target test`; web: typecheck + vitest + build. |
| 2 | `compose-config` | every PR and push | **Yes**: `ci.yml` job `compose` (`make compose-config`) | Renders dev, staging, prod overlays with throwaway values. Catches a missing `${VAR:?}` early. |
| 3 | `static` (CVE + SAST + secrets) | push, weekly, manual | **Yes**: `static.yml` (`make static`): pip-audit, osv-scanner, npm audit, Trivy, hadolint, bandit, semgrep, gitleaks | Weekly cron matters: a CVE appears after the merge. SARIF upload is off in the workflow (GitHub Advanced Security is needed for it only on private repositories; this repository is public). The secret scan (`gitleaks.sh`) covers the history of the checked-out commit only, not other branches or uncommitted files, with the default rules and the allowlist in `.gitleaks.toml`; a shallow clone or a failed, empty or commit-less run is a tool error (exit 2), not a pass. Raw output is kept as an artifact for 30 days. Mitigation suggestions currently take the form of the "fixed version" column in the summary table. |
| 4 | `build` | push to `staging` | **No** | Build api and web once, push to the registry by digest, sign, attach SBOM (§6). Compose currently has `build: ./api` and `build: ./web` and no `image:` key. See §4. |
| 5 | `deploy-staging` | after 4 | **No** | Pull the digest on the staging host and `up -d` with the staging overlay. |
| 6 | `edge-smoke` against staging | after 5 | **Partly**: `edge.yml` runs the edge suite against a **dev** stack started inside the runner | The existing job proves the Caddyfile logic. It does not prove staging's overlay, real ACME, real SMTP or the real domain. A new job must point `tests/scripts/test.sh --edge` and `tests/scripts/smoke-login.sh` at the staging URL. |
| 7 | `promote-prod` | after 6 green, on `main` | **No** (`deploy.yml.disabled` is an all-`if: false` skeleton) | Retag/re-pull the **same digest**, behind a protected `production` environment (§8). |
| 8 | `post-deploy smoke` + rollback | after 7 | **No** | Smoke login against prod. On failure, redeploy the previous digest (§10). |

## 4. What the repo does and doesn't give us for a digest-promotion pipeline

Checked against the files:

- `docker-compose.yml` pins third-party images as tag@digest (caddy, postgres, keycloak, valkey, oauth2-proxy) but `api` and `web` use `build:`. `docker-compose.prod.yml` and the `.env.prod.example` header say `up -d --build`. **Building on the prod host breaks "promote the same digest".** Proposed change, not yet made: the overlays reference `image: ghcr.io/<owner>/corroborate-api@${API_DIGEST}` and the same for web; `build:` stays only in the dev overlay.
- Environment separation is done and testable: base file plus `docker-compose.{dev,staging,prod}.yml`, project names `corroborate`, `corroborate-staging`, `corroborate-prod`; `api/app/config.py` `Settings` is the only env reader, with no defaults in staging/prod (`APP_ENV`, `ALLOWED_HOSTS`, `*_FILE` secrets); `caddy/dev/` uses `tls internal`, `caddy/acme/` uses ACME; prod/staging overlays have no Mailpit and no test user; secrets are files under `secrets/<env>/` mounted at `/run/secrets/<name>`. See `../environments.md` and `../../secrets/README.md`.
- `make compose-config` renders all three overlays without a stack.
- The base file carries the container hardening: `*hardened` anchor (cap_drop ALL, no-new-privileges), `read_only` on api and web, pinned digests, the Keycloak features-disabled list. **Keycloak is not `read_only`** (non-optimised `start` builds at boot); baking an optimised image is still planned and fits naturally into job 4.
- `.env`, `.env.*` (except the `*.example` files), `secrets/*` and `caddy-root-ca.crt` are gitignored. The pipeline must never commit or log them.
- Not in compose yet: OpenFGA and Dolt (both are `TODO` comments at the bottom of `docker-compose.yml`). Dolt persistence and backups therefore cannot be tested yet (§11).

## 5. What staging proves, and what it doesn't

Staging is the same overlay as prod with different values: a separate host, a separate domain, Let's Encrypt **staging** CA by default (untrusted by browsers, so rate-limit safe; the test client must trust it or skip verification for that one host).

| Check | Proves | Does not prove |
|---|---|---|
| unit (api: 6 test modules in `tests/api` plus the strict-xfail `planned/` set, web: vitest in `tests/web`) | logic and settings validation (e.g. prod refuses `localhost`, missing `ALLOWED_HOSTS`) | anything about the network or compose wiring |
| `compose-config` | the overlays render and the required variables are named | that the values are right or the containers start |
| static scan | known CVEs in locked dependencies and pinned images; common SAST patterns; secrets in git history | unknown bugs, logic flaws, a CVE disclosed tomorrow, anything in Keycloak's own config |
| edge suite on dev stack in the runner (`edge.yml`) | Caddyfile behaviour: spoofed `X-Auth-Request-*` and `X-Forwarded-*` ignored, CSRF 403s, unknown Host 421, security headers present | that staging/prod differ correctly (HSTS value, ACME, real SMTP) |
| edge suite + smoke login **against staging** (proposed) | the staging overlay end to end: real TLS chain, real mail relay, realm import, `sslRequired`, HSTS header as deployed | load behaviour, a malicious tenant, restore-from-backup, DNS/CDN problems in front of prod |
| strict-xfail "planned" tests (`tests/PLANNED.md`) | nothing yet: they fail on purpose until the feature exists | they are a to-do list, not coverage. Do not count them in a pass rate |

Not covered by any test today: Keycloak realm settings and the `--features-disabled` list (`tests/PLANNED.md` says so), the web UI beyond typecheck/vitest, and restore from backup. A weekly job that restores last night's backup into a throwaway staging stack would close the last one (§11).

## 6. Registry, signing, SBOM

| Option | Pros | Cons | Cost |
|---|---|---|---|
| **GHCR** (`ghcr.io`) | Same auth as Actions (`GITHUB_TOKEN`), no new account, OIDC-friendly, private packages supported | tied to GitHub; private-package quotas apply | Container storage and bandwidth are "currently free" per GitHub's billing docs, with a promise of a month's notice before that changes. General Packages quota on Free is 500 MB storage and 1 GB transfer; Actions pulls with `GITHUB_TOKEN` do not count. |
| Docker Hub | ubiquitous | rate limits on anonymous pulls, private repos are paid | free tier then paid **(est.)** |
| Self-hosted (Harbor, Zot, `registry:2`) | no third party | one more thing to patch and back up, and it must be internet-reachable by the deploy host | VPS share |
| Cloud registry (ECR, Artifact Registry) | good with that cloud's IAM | only worth it if hosting is there too | small per-GB **(est.)** |

**Proposed default: GHCR, private package.** It removes a credential class: the deploy host pulls with a short-lived token, not a stored Docker Hub password.

Supply chain (proposal, each is an add-on and can be phased):
- **Digest, not tag, is the identity.** Deploy configs carry `@sha256:...`. Tags like `staging` and `prod` are movable pointers for humans only.
- **Sign with cosign keyless** (Sigstore, GitHub OIDC identity), so there is no signing key to store or lose. The deploy step runs `cosign verify` against the expected workflow identity before `up -d`. This also lines up with OD-9, which already leans toward minisign for the transparency log: the two are separate, so image signing can use Sigstore while the log keeps minisign.
- **SBOM:** generate with Syft or Trivy (SPDX or CycloneDX) at build time; attach to the image as a cosign attestation. Then a CVE announced next month can be answered by "which deployed digests contain this package", not by guessing.
- Pin third-party action versions by commit SHA (already done in all four workflows) and keep Dependabot on for actions, Docker digests and lockfiles (`.github/dependabot.yml`; 04 §3.8).

## 7. Secrets

Layers, from most to least preferred:

1. **No stored secret at all:** GitHub → host/cloud via **OIDC** (short-lived tokens, trust bound to repo + branch/environment). Applies to registry push (GHCR uses the built-in token), cloud auth, and cosign. If the deploy path is SSH to a VPS, there is no OIDC for plain SSH. Options: a pull-based agent on the host (no inbound access needed, §9), or an SSH certificate CA with short validity, or a dedicated deploy key limited to one forced command.
2. **Actions environment secrets**, scoped to the `staging` and `production` environments, so a staging job cannot read prod values. Only what the pipeline itself needs (a deploy credential, an SMTP relay password for staging if it lives in Actions).
3. **File-based secrets on the host**: already how staging/prod work (`secrets/<env>/*` bind-mounted at `/run/secrets/`, read via `*_FILE`). The host holds the app's runtime secrets; the pipeline only ever delivers a digest. Long-term home for prod values is SOPS + age (06 §2): decrypt to the files at deploy time. The age key stays on the host or in a password manager, not in Actions.
4. **Rotation:** replace the file, `up -d` the services that use it. Rotating `oauth2_proxy_cookie_secret` logs everyone out (06 §7 has the playbook). `init-secrets.sh --files <env>` never overwrites, so rotation is a deliberate manual step. Write a rotation calendar (e.g. quarterly for service secrets, immediately on any suspected exposure) in the incident-response doc.
5. **Never in the pipeline:** the Caddy local root key (dev only; it stays in the `caddy_data` volume), `.env` files, `caddy-root-ca.crt`. The edge job's CA is regenerated per run and discarded, which is why it is not an Actions secret.

Planned hardening before the first real deploy: `seed-test-user.sh` reads only the keys it needs from `.env`. `TEST_USER_PASSWORD` must not exist in staging/prod (it is already absent from both overlays).

## 8. GitHub Environments, approvals, branch protection

- **Environments:** `staging` and `production`. Each holds its own secrets and variables (domain, SMTP host, ACME CA). `deploy.yml.disabled` already names `environment: production`.
- **Deployment branches:** restrict `production` to `main` and `staging` to `staging`. Available for public repositories, including this one; private repositories need Pro/Team or above.
- **Required reviewers (the manual gate before prod):** GitHub's docs (fetched 2026-12-21): "If you are on a GitHub Free, GitHub Pro, or GitHub Team plan, required reviewers are only available for public repositories." Wait timers and the "prevent admin bypass" option have the same limit. Corroborate is public, so these are available; the approval gate itself is still open (OD-18). Public visibility also gives free Actions minutes and SARIF code-scanning upload. It publishes the code, `docs/` and history (gitleaks covers secrets in history, not privacy). OD-12 leans AGPL for the code. Options for the gate:
  1. Required reviewers on the `production` environment.
  2. Promotion only via a **pull request into `main`** that needs an approving review (branch protection "require PR + approving review", and status checks must pass), plus `workflow_dispatch` with a typed confirmation. This also works on a private repository, although which branch-protection features a private repository gets on the Free plan has not been verified.
  3. Enterprise plan, relevant only for a private repository: cost is per seat **(est.: high for a solo project)**.
- **Branch protection (any plan where available):** `main` and `staging`: require PR, require status checks (`ci`, `static`, `edge`, the staging smoke), no force-push, no deletion, linear history. For a one-person project, "require approval" means self-approval is impossible, so a second approver has to be named (Q5).
- **Least privilege in workflows:** already `permissions: contents: read` at the top of each file; keep deploy jobs on explicit `id-token: write` / `packages: write` only where needed; `persist-credentials: false` on checkout (already set).
- `pull_request` from forks must never see secrets; keep the deploy jobs off `pull_request_target`.

## 9. Where staging and prod run

Constraints from the docs: production is not hosted on a residential network (06 §1, R5). Staging needs a **separate host** from prod (the overlays share project-name isolation, but the published port 443 collides on one box, and ACME needs 443 for TLS-ALPN-01, see the overlay comments).

| Option | Shape | Deploy mechanism | Monthly cost for staging + prod **(est.)** | Fits Corroborate? |
|---|---|---|---|---|
| **A. Two small VPSs, compose** | one VPS each, `docker compose` as today | (1) CI over SSH: `docker compose pull && up -d`, or (2) pull-based agent on the host | about 2 × a 2 vCPU / 4 GB VPS. Hetzner-class: roughly €4–10 each (est.: prices rose in 2026 and the live price page could not be read; verify); DigitalOcean/Linode-class about $12–24 each (est.). **Total about $10–50.** Staging can be a single VPS shared with prod only if ports/ACME are solved; not recommended | **Best fit.** The compose file is already the deployment unit (NFR-16, 06 §2). Keycloak, Postgres, Valkey and Dolt are stateful, which suits one host with volumes |
| B. One VPS, staging ephemeral | create staging per release, destroy after tests | Terraform/hcloud CLI in the workflow | one VPS plus pennies of hourly billing for staging (Hetzner bills hourly with a monthly cap, per its site) | Good cost control; more pipeline code; no long-lived staging for restore drills |
| C. Small Kubernetes | managed k8s, 2–3 nodes per env, Helm/Kustomize | Argo CD / Flux (pull), or `helm upgrade` | control plane often free or about $70 (est.) plus nodes; **realistically $60–200** | Over-built for one team and the compose-as-unit decision. Stateful Keycloak/Postgres/Dolt on k8s means operators or managed databases |
| D. Managed container service | Cloud Run / ECS-Fargate / Azure Container Apps | cloud CLI with OIDC | managed Postgres alone is typically $15+/env (est.); **$80–250** (est.) | Awkward: oauth2-proxy + Caddy + Keycloak + Valkey sidecars, stateful Dolt. Best OIDC story, worst fit |

**Pull-based deploy agents** (decision Q1b): the host polls or is told "digest X is approved", so no inbound SSH from the internet.
- **Watchtower:** the `containrrr/watchtower` repository was **archived on 2025-12-17** and is read-only; it still runs but gets no fixes. Community forks exist and would need vetting. It follows tags, not an approval flow, so it is a poor match for "staging passes, then promote".
- **Komodo, Portainer, Dockge** and similar: actively developed compose managers with webhooks and GitOps modes. Their current versions, features and licences have not been verified; check before choosing.
- **Simplest pull model:** a small script on the host triggered by a GitHub-signed webhook or run on a timer that reads a "desired digest" file from the repo, verifies the cosign signature, then `docker compose up -d`. Fewer moving parts than a platform, and the verify step is explicit.
- **SSH push:** simplest to write and read. Use a dedicated user with a forced command (`command="/opt/corroborate/deploy.sh"`), the key stored in the `staging`/`production` environment secret, and restrict the VPS firewall to GitHub's Actions IP ranges **(est. burden: the ranges change)**, or use a self-hosted runner on the host. Compare with an agent: push is easier now; pull has a smaller attack surface.

## 10. Rollback

- The previous digest is the rollback target. The deploy job records `{env, digest, time, commit}` on the host (`/opt/corroborate/releases.log`) and as a GitHub Deployment.
- `rollback` is a `workflow_dispatch` job (same `production` environment gate) taking a digest or "previous", running the same deploy script.
- Database changes are the hard part. Realm and Postgres/Dolt migrations must be **backward-compatible for one release** (expand, deploy, contract), or a rollback needs a restore. Keycloak upgrades follow its migration notes (06 §2); take a `pg_dump` before any Keycloak version bump, which is a pre-deploy step in the prod job.
- Automatic rollback only on the smoke test failing right after deploy; anything else is a human decision.

## 11. Production hardening checklist

Current state read from the files on 2026-12-22; "planned" means not yet implemented.

| Item | State | Evidence / next step |
|---|---|---|
| Keycloak `sslRequired` | **Done as a setting**: `keycloak/realm-corroborate.json` uses `"sslRequired": "${KC_SSL_REQUIRED}"`; `.env.prod.example` sets `external` | `external` works with the internal http back-channel (oauth2-proxy talks to `keycloak:8080`). `all` would break that. Master realm's own `sslRequired` is set separately by Keycloak and should be checked against a running stack; **not verified**. Add a staging check that reads the realm settings through the admin API |
| Security headers | **Done in Caddyfile**: CSP, `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`, `Cross-Origin-Resource-Policy`, COOP, `Permissions-Policy`, `-Server`; applied everywhere except `/auth/*` (Keycloak sends its own) | Asserted by `tests/edge/test_edge_headers.py`. Add a staging run that asserts the same headers against the real domain |
| HSTS | **Done, value from env**: `HSTS_VALUE` is required (`${HSTS_VALUE:?...}`); prod example is `max-age=31536000; includeSubDomains`, no `preload` on purpose | Decide on preload (hard to undo) after staging has run clean for a while. Start prod with a short max-age, then raise |
| TLS | **Done**: ACME for staging/prod, `strict_sni_host on`, unknown Host answers 421, catch-all `:PORT` site | Needs a real domain (Q4). Staging uses Let's Encrypt staging CA by default |
| Mailpit, test user, `.test` hosts, `localhost` allow-list entries | **Done**: absent from staging/prod overlays; `Settings` rejects `localhost`, `127.0.0.1`, `*.test`, `*` outside dev | covered by `tests/api/test_config.py` |
| Admin console exposure | **Done** | Public `/auth` is an allow-list; console, admin API and `master` are on a loopback-only listener. `master` needs `scripts/harden-master-realm.sh` after first start. Not run on staging or prod |
| Coraza WAF + OWASP CRS | **Planned** (`TODO(prod)` in Caddyfile; 04 §3 puts it in M5) | Needs a Caddy build with the Coraza module, so a custom image, which fits job 4. Run in detection-only on staging first and tune before enforcing |
| CrowdSec bouncer | **Planned** (same TODO) | Another container plus Caddy bouncer; needs log access. Decide with the CDN question (04 §3, R5) |
| Rate and size limits | **Done** | `ratelimit` service plus Caddy body, header and timeout limits; per client address. Recheck if a CDN or proxy is put in front |
| CDN / DDoS layer | **Planned**, a privacy trade-off (a third party sees traffic; R5) | To be decided by the maintainer |
| Backups | **Partly built** (06 §3) | Manual encrypted Keycloak backup and tested restore. Scheduling, retention, off-site copy, staging drill and the other stores are not built |
| Dolt data persistence | **Not testable yet**: no Dolt service in compose (`TODO: dolt`) | When added: named volume, internal network only, own project volumes per env (the overlays already separate project names), include the volume in backup and restore tests. Postgres for Keycloak already uses a volume |
| Keycloak `read_only` / optimised build | **Planned** (see `../implementation-notes.md`) | Bake an optimised image in job 4 so the container can drop the writable layer |
| api/web healthchecks | **Done**: `HEALTHCHECK` in both Dockerfiles; compose uses `service_healthy` where defined | edge job already waits with `--wait` |
| Monitoring and alerting | **Account alerts built** (06 §4.1) | Cert expiry, backup age and 5xx alerts are not built |

The requirement for CVE detection with mitigation suggestions is met by `static.yml` for detection and the "fixed version" column. Automatic update PRs come from Dependabot (`.github/dependabot.yml`), which takes effect once the file is on the default branch. A signing and SBOM workflow (`release-sign.yml`) exists, stops without a registry (OD-17) and has never run.

## 12. What the pipeline costs to run **(est. unless noted)**

- **GitHub Actions:** the repository is public, so standard hosted runners are free. On a private repository each plan includes a monthly amount of "included compute usage", shared across standard hosted-runner minutes, and usage beyond it is billed (GitHub's billing page, fetched 2026-12-21). **Standard runners in public repos are free; self-hosted runners are free.** The per-minute dollar rate and the exact included amount could not be confirmed on a primary page; third-party write-ups put Linux at about $0.006/min and the Free allowance at about $12/month, roughly 2,000 minutes **(est., unverified)**.
- **Rough minutes per push** (estimate; not yet measured): unit 5–8, compose 1, static 15–30 (Trivy pulls images; semgrep pulls rules), edge 10–20, build 5–10. That is roughly 40–70 minutes per push to `staging`, so a few dozen pushes a month would exhaust a Free allowance if the repository were private. Cost mitigations: `concurrency: cancel-in-progress` (already set), path filters, run `static` weekly plus on `staging`/`main` only, and cache Trivy's DB and the docker layers.
- **Scan DB downloads:** Trivy and osv-scanner download vulnerability databases on each run. The Trivy cache is mounted from `$OUT/trivy-cache` in `trivy-images.sh`, which a runner discards. Add `actions/cache` for it, otherwise each run re-downloads. DB hosts also rate-limit anonymous pulls (a known Trivy failure mode); this has not been observed here.
- **Runner choice:** GitHub-hosted `ubuntu-latest` for everything now. A **self-hosted runner** on a small VPS is free in Actions minutes and can reach staging privately, but it executes untrusted PR code with network access to the deployment infrastructure, so it must not be used on a public repository (including this one) or for fork PRs.
- **Storage:** artifacts (`static-out`, 30-day retention) and GHCR images count toward the Packages/Actions storage pool where private (GHCR packages in the proposed default are private). Prune old image digests, keeping the last N prod digests for rollback.
- **Registry:** GHCR container storage and transfer are currently free per GitHub (promised notice before change). Cosign keyless uses public Sigstore services, no fee.

## 13. Open questions

Apart from repository visibility, none of these is decided. The "lean" is the default if no decision is made, chosen to be reversible. Those that block a delivery milestone are also tracked in `OPEN-DECISIONS.md` (OD-16 to OD-22).

1. **Hosting target (Q1).** Two small VPSs with compose (option A), ephemeral staging (B), k8s (C) or managed (D)? Lean: A. Which provider and region? (EU/US matters for the jurisdiction and takedown story in OD-8.)
   - **Q1b.** SSH push, or a pull agent on the host? Lean: SSH push with a forced command first; revisit when there are two deploy targets.
2. **Registry (Q2).** GHCR private package? Lean: yes.
3. **Repository visibility and approval gate (Q3).** Visibility is decided: the repository is public, which gives free Actions minutes, required reviewers and code-scanning upload. The approval gate is still open: an Environment reviewer or a PR review on `main` (§8).
4. **Domains (Q4).** One domain for prod and one for staging (e.g. a subdomain)? Staging needs a real name for ACME. Passkeys bind to the RP ID (`webAuthnPolicyPasswordlessRpId` = `PUBLIC_HOST`), so staging and prod credentials never cross; the prod name must be decided before anyone registers a passkey there.
5. **Approvals policy (Q5).** Who approves a prod promotion, and is there a second person? With a single maintainer, a typed-confirmation `workflow_dispatch` plus a passing staging run is the practical gate. Whether that is enough for a platform handling a sensitive subject is open.
6. **Staging lifetime (Q6).** Always-on (restore drills, soak tests, a standing smoke target) or ephemeral per release (cheaper)? Lean: always-on while it is a small VPS.
7. **Who gets prod access (Q7).** Only the maintainer, an organisation, or also a second admin for the two-person takedown rule (06 §6)? This decides GitHub org membership, SSH keys and who holds the age key.
8. **Branching (Q8).** Long-lived `staging` branch (as the workflows assume) or tag-based promotion from `main`?
9. **Budget (Q9).** Monthly ceiling for hosting + pipeline + domain. The rough range for option A is $10–50 plus a domain **(est.)**; nothing has been bought.
10. **Image signing and SBOM (Q10).** Phase in cosign + SBOM now, or after the first prod deploy? Lean: before, since adding it later means re-signing history.
11. **Auto-update PRs (Q11).** Answered: Dependabot is configured (`.github/dependabot.yml`); it takes effect once on the default branch.
12. **CDN/WAF (Q12).** Is a third party seeing traffic acceptable (R5)? It gates the Coraza/CrowdSec/CDN order in §11.

## 14. Sources (retrieved 2026-12-21)

- GitHub Docs, Deployments and environments: https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments (primary: required reviewers and wait timers are public-repo-only on Free/Pro/Team; deployment branches on private repos need Pro/Team).
- GitHub Docs, How use of GitHub Actions is measured: https://docs.github.com/en/billing/concepts/product-billing/github-actions (primary: included compute usage model, public and self-hosted runners free).
- GitHub Docs, How use of GitHub Packages is measured: https://docs.github.com/en/billing/concepts/product-billing/github-packages (primary: private quota, Actions downloads with `GITHUB_TOKEN` exempt). The "container registry currently free" statement was taken from a search summary of GitHub's billing docs, not re-read in full.
- Per-minute rate and dollar allowance: third-party posts on dev.to citing GitHub's Dec 2025 changelog ("Update to GitHub Actions pricing", https://github.blog/changelog/2025-12-16-coming-soon-simpler-pricing-and-a-better-experience-for-github-actions/). **Not confirmed on a primary page.**
- Watchtower archived 2025-12-17: reported by linuxiac.com ("Docker Update Tool Watchtower Reaches End of Maintenance"); not read on the repo itself.
- Hetzner: the price page renders prices with JavaScript and the fetch returned none; search results conflicted (a June 2026 increase is reported). **All VPS prices above are estimates.** Hetzner's own page does confirm hourly billing with a monthly cap and 20 TB EU traffic.
- Komodo/Portainer/Dockge, managed Kubernetes and managed container service prices: not researched; the figures in §9 are rough estimates.

## Open issues

OD-16 (hosting target), OD-17 (registry and image signing), OD-18 (approval gate; visibility is decided), OD-19 (domains and production access), OD-20 (staging lifetime), OD-21 (promotion branching), OD-22 (budget). Related: OD-8, OD-9, OD-12.
