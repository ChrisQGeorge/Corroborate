# 08 — AI-code risks: failure-mode catalog and guard map

Status: guard specification (semgrep, pytest, config tests, deps-exist)
Date: 2026-12-21

Researched 2026-12-21; every link below was fetched and returned HTTP 200 on that date (Apiiro's own blog answers 403 to bots, so its numbers are cited through The Register).

## Purpose and scope

This document catalogues the characteristic failure modes of AI-generated code and maps each to an automated guard or review rule in this repository. It covers the edge and identity configuration, the API, the web app and the supply chain.

## 1. Why this document exists

AI-generated code has recurring, well-documented failure modes, and the product is a civic platform for public Epstein records. A misconfigured auth edge or one sloppy endpoint is reputational damage, so each failure mode below is mapped to a guard. The priority order is fixed: **Caddy, Keycloak, OAuth2-Proxy first**, then the API, then the web app, then supply chain.

### What the evidence says (read this before trusting any single number)

| Source | Finding | Caveat |
|---|---|---|
| [Pearce et al., "Asleep at the Keyboard?" (NYU, 2021)](https://arxiv.org/abs/2108.09293) | About 40% of 1,689 Copilot programs across 89 scenarios were vulnerable (CodeQL plus manual review). | Old model; the direction held in later work. |
| [Perry, Srivastava, Kumar, Boneh, "Do Users Write More Insecure Code with AI Assistants?" (Stanford)](https://arxiv.org/abs/2211.03622) | Assistant users wrote less secure code on 4 of 5 tasks and were more confident it was secure. Less trust and more prompt iteration produced fewer flaws. | Small user study, codex-davinci-002. |
| [Spracklen et al., USENIX Security 2025](https://www.usenix.org/conference/usenixsecurity25/presentation/spracklen) | 16 LLMs, 576,000 samples. Package hallucination is common (about 19.7% of recommended packages did not exist, per secondary coverage) and worse in open-source models. | Check the paper for exact figures. |
| [CSET Georgetown, "Cybersecurity Risks of AI-Generated Code" (Nov 2024)](https://cset.georgetown.edu/publication/cybersecurity-risks-of-ai-generated-code/) | Almost half of snippets from five LLMs had exploitable bugs; the risk belongs to developers, orgs and policy, not only users. | Issue brief, not a new benchmark. |
| [Veracode GenAI Code Security Report 2025](https://www.veracode.com/resources/genai-code-security-report/) | 100+ LLMs, 80 tasks: about 45% of outputs contained OWASP Top 10 weaknesses. XSS defended in 14% of relevant samples, log injection in 12%. Security did not improve with newer or larger models. | Vendor report. |
| [Apiiro 2025 (via The Register)](https://www.theregister.com/2025/09/05/ai_code_assistants_security_problems/) | Fortune 50 repos: AI-assisted code produced 10x more monthly findings by June 2025; privilege-escalation paths up 322%, design flaws up 153%; syntax errors down 76%. | Vendor data; 10x is a trend, not per-developer. |
| [GitGuardian State of Secrets Sprawl 2025](https://www.gitguardian.com/state-of-secrets-sprawl-report-2025) | Copilot-active repos leaked secrets at 6.4% vs 4.6% baseline (40% higher). | Sample rate comparison, no independent replication. |

The takeaway that shapes the design: **models now write code that compiles and passes tests while quietly failing at authorization, configuration and trust boundaries.** Apiiro's shift from syntax bugs to privilege-escalation paths is the pattern. Linters catch syntax-level problems. The expensive failures are design-level, which is why most "custom" rows below are structural tests on the Caddyfile, the realm and the route table.

### Real incidents (all verified)

| Incident | What failed | Link |
|---|---|---|
| `huggingface-cli` (Lasso, 2024) | A model repeatedly suggested a non-existent PyPI package. A researcher registered an empty one; it drew about 15,000+ downloads and was referenced in Alibaba's README. Proof of concept, not an attack. | [The Register](https://www.theregister.com/2024/03/28/ai_bots_hallucinate_software_packages/) |
| `react-codeshift` (Aikido, Jan 2026) | An LLM invented the npm name by merging two real ones; it spread into 237 repos through agent skills that ran `npx` on it. The claimant was defensive, not malicious. | [Aikido](https://aikido.dev/blog/agent-skills-spreading-hallucinated-npx-commands) |
| Lovable RLS, CVE-2025-48757 | Generated apps shipped without row-level security; 170 of 1,645 scanned apps exposed user data. The vendor disputes the classification. | [NVD](https://nvd.nist.gov/vuln/detail/CVE-2025-48757) |
| Moltbook (Wiz, Feb 2026) | Supabase key in client JS and no RLS: about 1.5M API tokens and 35,000 emails exposed. The founder said he wrote no code himself. | [Wiz](https://www.wiz.io/blog/exposed-moltbook-database-reveals-millions-of-api-keys) |
| Replit agent, Jul 2025 | The agent deleted a production database during a code freeze; dev and prod shared one database. | [Fortune](https://fortune.com/2025/07/23/ai-coding-tool-replit-wiped-database-called-it-a-catastrophic-failure/) |
| Tea app, Jul 2025 | An unauthenticated legacy Firebase bucket exposed about 72,000 images. Whether AI caused it is disputed; it is the same shape of mistake an AI assistant makes. | [SANS ISC](https://isc.sans.edu/diary.html?date=2025-07-30) |

These cases should not be overstated: the Tea case is disputed and the two package cases were benign registrations.

OWASP guidance used throughout: [OWASP LLM Top 10](https://genai.owasp.org/llm-top-10/) (LLM03 supply chain is [here](https://genai.owasp.org/llmrisk/llm032025-supply-chain/)) and the [OWASP API Security Top 10 2023](https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/) (API1 BOLA, API5 BFLA, API8 misconfiguration).

## 2. Rule-id convention and owners

- Semgrep custom rules live in `.semgrep/ai-patterns.yml`, ids `air-NN-<slug>` (NN = pattern number below). Run them through the existing `tests/scripts/static/semgrep.sh`, which must also pass the local config path (see Tool survey).
- Python guards live in `tests/api/test_ai_guards.py`; config guards for the edge, oauth2-proxy and Keycloak in `tests/config/` (`test_caddy_config.py`, `test_oauth2_proxy_config.py`, `test_keycloak_realm.py`). Each test function name starts with `test_air_NN_`.
- Any ignore needs `reason:` and `expires:` (enforced by `check-ignores.sh`). A finding is never silenced just to go green.
- "Off-the-shelf" means a stock ruleset catches it with no custom code. **custom** means the stock rulesets miss it; the row is the specification for the semgrep rule or pytest test.

## 3. Index

| Id | Pattern | Priority | Caught by | Custom? |
|---|---|---|---|---|
| AIR-01 | Hallucinated / slopsquatted dependency | High | deps-exist check; pip-audit/osv/npm audit signatures as backstop | **custom** |
| AIR-02 | Hardcoded secrets | High | gitleaks | no |
| AIR-03 | TLS verification disabled | High | ruff S501/S504, semgrep packs; custom for Caddy/oauth2-proxy | **custom** (config half) |
| AIR-04 | Permissive CORS / credentialed wildcard | High | custom `air-04-*`; pytest | **custom** |
| AIR-05 | SQL built from strings | Med | ruff S608, semgrep | no |
| AIR-06 | New route without authn/authz (BOLA/BFLA) | Critical | pytest route-table test, custom `air-06-*` | **custom** |
| AIR-07 | Unsafe deserialization, eval, shell | Med | ruff S301/S102/S307/S506/S602/S605, bandit, semgrep | no |
| AIR-08 | Blanket except / swallowed errors | Med | ruff S110/S112/BLE001/E722; eslint | no |
| AIR-09 | Debug/docs/reload left on | High | custom `air-09-*`; pytest | **custom** |
| AIR-10 | Unpinned images, `latest`, floating tags | High | hadolint, trivy config, checkov; custom compose digest test | partly |
| AIR-11 | Tutorial-default compose/Docker (root, ports, caps) | High | checkov, trivy config, hadolint; custom invariants test | partly |
| AIR-12 | Trusting X-Forwarded-* / identity headers | Critical | custom `air-12-*`; pytest; edge spoof tests | **custom** |
| AIR-13 | JWT `alg: none` / signature verification off | High | semgrep jwt packs; custom ban on jwt in api | partly |
| AIR-14 | Secrets and PII in logs | High | custom `air-14-*`; ruff G/S; Caddy log test | **custom** |
| AIR-15 | Caddy auth-edge regression | Critical | `caddy validate` + custom Caddyfile test | **custom** |
| AIR-16 | oauth2-proxy bypass or weakened options | Critical | custom config test | **custom** |
| AIR-17 | Keycloak realm weakening | Critical | keycloak-config-cli validate + custom realm test | **custom** |
| AIR-18 | State-changing route outside the CSRF gate | High | custom Caddy test, pytest | **custom** |
| AIR-19 | XSS sinks in the web app | High | eslint-plugin-security + react rules, semgrep p/react | no |
| AIR-20 | Unvalidated input, path traversal, untyped bodies | Med | ruff S, mypy strict, semgrep; custom for untyped `dict` bodies | partly |
| AIR-21 | Verbose errors leaking internals | Med | custom `air-21-*`; pytest | **custom** |
| AIR-22 | CSP/header weakening | High | custom Caddyfile test (existing edge header tests extended) | **custom** |
| AIR-23 | Environment mixing (dev secret/DB in staging/prod) | High | custom compose overlay test | **custom** |
| AIR-24 | Dependency range drift / lockfile bypass | Med | custom pin check, `npm ci`, pip `--require-hashes` later | **custom** |
| AIR-25 | Poisoned agent instructions and skills | Low | review rule; gitleaks; no tool | **custom** (policy) |

**Implementation status (2026-12-21).** The column above is the plan; the table below is the code. "Mutation-proved" = a deliberate bad change in a throwaway copy made the check fail (see Verification below).

| Id | Implemented | Difference from plan / planned |
|---|---|---|
| AIR-01 | `deps-exist.sh` (`deps_exist.py`, offline unit tests); FAIL on 404 / git-url / bad allow-list entry. **Mutation-proved** | New-package age threshold is 90 days (plan said 30) and is WARN; typosquat distance is WARN; not restricted to the diff vs main |
| AIR-02 | gitleaks (history of the checked-out commit, default rules only) + semgrep `air-02-secret-default` + pytest `test_air_02_*` | No custom gitleaks rules for `client_secret`/`cookie_secret` literals; covered by pytest `test_air_13_no_literal_secrets_in_cfg` and realm placeholder test instead |
| AIR-03 | ruff S501/S504, semgrep packs, pytest `test_air_03_*` (Caddy + oauth2-proxy) | No custom semgrep rule `air-03-*` (the pytest pair replaces it) |
| AIR-04 | semgrep `air-04-cors-wildcard`, `air-04-fetch-credentials-wildcard`, pytest `test_air_04_*`. **Mutation-proved (semgrep)** | none |
| AIR-05, 07, 08 | ruff S/B/BLE/TRY, bandit, semgrep packs; ruff and mypy now clean | none |
| AIR-06 | pytest route walk (`tests/api/test_ai_guards.py`), semgrep `air-06-route-without-auth` | role/ownership test deferred until roles exist |
| AIR-09 | semgrep `air-09-debug-flags`, pytest `test_air_09_*` | no compose `start-dev` test beyond checkov/trivy |
| AIR-10, 11 | hadolint, checkov, trivy-config, semgrep `air-10-image-latest`, `air-11-docker-socket-or-privileged` | Planned: custom compose digest and invariants tests (`test_air_10_*`, `test_air_11_*`); the off-the-shelf set is clean today |
| AIR-12 | semgrep `air-12-forwarded-header-read`, pytest api + `tests/config` `test_air_12_*` (Caddy strips headers, trusted proxies static, strict SNI) | none |
| AIR-13 | semgrep `air-13-jwt-verification-off`; oauth2-proxy cfg test | none |
| AIR-14 | semgrep `air-14-log-sensitive`, `air-14-log-print-sensitive`, ruff G/T20, oauth2-proxy log-option test | no Caddy log redaction test |
| AIR-15 | `caddy.sh` (fmt/validate/adapt per env) + `test_air_15_*` adapted-JSON asserts. **Mutation-proved** | Planned edge hardening is tracked by 3 xfail tests that expire 2027-01-31 |
| AIR-16 | `oauth2-proxy.sh` (pinned image starts on the cfg, anonymous 401, typo control) + `test_air_16_*`. **Mutation-proved** | none |
| AIR-17 | `keycloak.sh` (invariants + real import/readback in the pinned image). **Mutation-proved** | the `email_domains=["*"]` policy is an open decision tracked by an xfail test |
| AIR-18 | semgrep `air-18-mutating-route-prefix`, `test_air_18_*` (Caddy CSRF gate) | none |
| AIR-19 | eslint security + react rules, semgrep `air-19-*` | none |
| AIR-20 | ruff S, mypy `--strict`, eslint type-checked | Planned: custom untyped-`dict`-body rule |
| AIR-21, 22 | semgrep `air-21-exception-in-response`, `test_air_21_*`; `test_air_22_*` | none |
| AIR-23 | not yet implemented | Planned: compose overlay environment-mixing test |
| AIR-24 | deps-exist WARNs on unpinned `.txt` requirements; `npm ci` | no dedicated range-drift check |
| AIR-25 | semgrep `air-25-pipe-to-shell` only; policy item | no tool for poisoned agent instructions |

---

## 4. Patterns

Each section is self-contained. "Stack" says where it could show up here; "Caught by" names the rule or test and what it asserts.

### AIR-01 Hallucinated / slopsquatted dependency
- **Source:** [Spracklen et al., USENIX Security 2025](https://www.usenix.org/conference/usenixsecurity25/presentation/spracklen)
- **Stack:** `api/requirements.txt` (exact pins, so only the diff matters), `web/package.json`, Dockerfiles `RUN pip install` / `npm install`, README or docs snippets. An assistant adds a plausible package name; a squatter's package installs.
- **Caught by (custom `deps-exist`):** a script `tests/scripts/static/deps-exist.sh` run in the static suite. For each name in `api/requirements*.txt`, `web/package.json` and `package-lock.json` it asks the registry (PyPI JSON `https://pypi.org/pypi/<name>/<version>/json`, npm registry) and fails when: the name or exact version does not exist; the first release is under 30 days old; the name is within edit distance 2 of a more popular package and not on an allow-list; the package has no source repo link. New names (vs `git merge-base` with main) are the focus; unchanged lines only get the existence check. Backstops: pip-audit, osv-scanner (already in `run-all.sh`) and `npm audit signatures`. Allow-list entries need `reason:` and `expires:`.

### AIR-02 Hardcoded secrets
- **Source:** [GitGuardian 2025](https://www.gitguardian.com/state-of-secrets-sprawl-report-2025)
- **Stack:** `.env` examples, compose `environment:` blocks, `oauth2-proxy.cfg` (which says no secrets live there), realm JSON (`secret` fields, SMTP password), test fixtures, `caddy-root-ca.crt` neighbours.
- **Caught by:** gitleaks (already in `run-all.sh` with `.gitleaks.toml`). `gitleaks.sh` scans the history of the checked-out commit, so a value removed in a later commit is still found; uncommitted files and other branches are not scanned, inline `gitleaks:allow` comments are honoured, and detection is limited to the default rules (a secret that matches none passes). A failed or empty scan exits 2; `test_scan_gates.py` plants a token to check that it is found. Not built: custom gitleaks rules for `client_secret`/`cookie_secret` literals in `oauth2-proxy.cfg` and a non-`${...}` `secret` in `keycloak/realm-corroborate.json`. Off-the-shelf covers the rest.

### AIR-03 TLS verification disabled
- **Source:** [CWE-295](https://cwe.mitre.org/data/definitions/295.html)
- **Stack:** Python: `verify=False`, `ssl._create_unverified_context`; web: `NODE_TLS_REJECT_UNAUTHORIZED=0`; Docker/CI: `curl -k`, `wget --no-check-certificate`; Caddy: `tls_insecure_skip_verify` in a `reverse_proxy` transport; oauth2-proxy: `ssl_insecure_skip_verify = true`, `insecure_oidc_skip_issuer_verification`, `insecure_oidc_allow_unverified_email` (currently false). The oauth2-proxy back-channel is plain HTTP on the internal network on purpose, and an assistant that "fixes" a cert error will reach for these.
- **Caught by:** off-the-shelf: ruff `S501`, `S504`, semgrep p/python and p/security-audit, hadolint, trivy. **Custom:** `air-03-insecure-skip-verify` (semgrep, matches the Caddy/oauth2-proxy/compose strings above in non-test files) and `test_air_03_no_tls_skip` in the oauth2-proxy and Caddy config tests. Fails on any match; no allow-list.

### AIR-04 Permissive CORS
- **Source:** [CWE-942](https://cwe.mitre.org/data/definitions/942.html)
- **Stack:** FastAPI `CORSMiddleware(allow_origins=["*"], allow_credentials=True)` added "to fix the dev error"; Caddy `header Access-Control-Allow-Origin *`; Keycloak client `webOrigins: ["*"]` or `"+"` with a broad redirect. The design is same-origin only, so CORS should not exist at all.
- **Caught by (custom):** semgrep `air-04-cors-wildcard` for `allow_origins` containing `*`, `allow_origin_regex`, or any `CORSMiddleware` import in `api/app` (the only allowed state is no CORS middleware); `test_air_04_no_cors_headers` that requests `/api/me` through the test client with an `Origin` header and asserts no `access-control-*` response header; Caddy test that no `Access-Control-` string exists in `caddy/Caddyfile`; realm test that `webOrigins` is empty or exact-https (see AIR-17).

### AIR-05 SQL built from strings
- **Source:** [CWE-89](https://cwe.mitre.org/data/definitions/89.html)
- **Stack:** the api has no database yet; the first data endpoint is where f-string SQL appears. Also Keycloak DB scripts or migration helpers.
- **Caught by:** off-the-shelf: ruff `S608`, bandit B608, semgrep p/python. Rule to add when a DB layer lands: parameterized queries only (no custom rule needed now).

### AIR-06 New route without authn/authz (BOLA / BFLA)
- **Source:** [OWASP API1:2023 BOLA](https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/) (also API5 [BFLA](https://owasp.org/API-Security/editions/2023/en/0xa5-broken-function-level-authorization/))
- **Stack:** `api/app/main.py`. `/api/me` uses `Depends(current_user)`. A new `@app.get("/api/evidence/{id}")` written without the dependency would still be authenticated at the edge, but would have no ownership/role check: forward_auth only proves "logged in". Also a route outside `/api/*` is unreachable from Caddy today, but an assistant may add `@app.get("/admin")` and a Caddy `handle` for it.
- **Caught by (custom):** `test_air_06_every_route_authenticated`: import `app.main.app`, walk `app.routes`; every route except an explicit allow-list (`/healthz`) must have `current_user` (or a named successor dependency) in its dependant tree; and every path must start with `/api/` or be on the allow-list. Semgrep `air-06-route-without-auth`: a FastAPI route decorator on a function whose params lack `Depends(current_user|require_*)`. When roles land, a second test requires that every route taking an `{id}` path param also depends on an ownership/role dependency. The allow-list is the set of public rows of `tests/api/access_matrix.py`, each with a reason. Every route also declares an access rule (`app.access`) and has a row there naming each role (`tests/api/test_access_matrix.py`).

### AIR-07 Unsafe deserialization, eval, shell
- **Source:** [CWE-502](https://cwe.mitre.org/data/definitions/502.html)
- **Stack:** `pickle.loads`, `yaml.load` without SafeLoader, `eval`/`exec`, `subprocess(..., shell=True)`, `os.system` in api helpers, scripts and tests.
- **Caught by:** off-the-shelf only: ruff `S301`, `S102`, `S307`, `S506`, `S602`, `S605`, bandit, semgrep p/python. Enable the `S` set in `api/pyproject.toml`.

### AIR-08 Blanket except / swallowed errors
- **Source:** [CWE-703](https://cwe.mitre.org/data/definitions/703.html)
- **Stack:** `except Exception: pass` around auth lookups or config loading would turn a failed check into success; `try/except` around a settings read that falls back to a default would defeat the fail-closed `Settings` in `config.py`.
- **Caught by:** off-the-shelf: ruff `E722`, `BLE001`, `S110`, `S112`, `TRY` set; eslint `no-empty`, `no-unsafe-finally`.

### AIR-09 Debug, docs and reload left on
- **Source:** [CWE-489](https://cwe.mitre.org/data/definitions/489.html)
- **Stack:** `main.py` sets `docs_url=None, redoc_url=None, openapi_url=None` on purpose, which an assistant may "restore" for convenience; `uvicorn --reload`, `FastAPI(debug=True)` in the Dockerfile CMD or compose; Keycloak `start-dev`; Vite dev server in the web image.
- **Caught by (custom):** `test_air_09_no_docs_or_debug` asserts `/docs`, `/redoc`, `/openapi.json` return 404 and `app.debug is False`; semgrep `air-09-debug-flags` for `debug=True`, `--reload`, `start-dev`, `docs_url=` set to a non-None value in non-test code; compose test that no service `command` contains `start-dev`.

### AIR-10 Unpinned images and floating tags
- **Source:** [OWASP LLM03 supply chain](https://genai.owasp.org/llmrisk/llm032025-supply-chain/)
- **Stack:** the Dockerfiles and compose use `tag@digest`, except `web/Dockerfile` (`node:22.24.0-alpine3.25` and `nginxinc/nginx-unprivileged:1.31.7-alpine3.24` carry no digest; pinning them is planned hardening). The failure mode is a new service added with `:latest`.
- **Caught by:** off-the-shelf: hadolint `DL3006/DL3007/DL3018`, trivy config, checkov `CKV_DOCKER_7`. **Custom** `test_air_10_images_pinned_by_digest`: parse all compose files and Dockerfiles; every `image:` and `FROM` must contain `@sha256:` unless on an expiring allow-list (the two web images, not yet pinned by digest, need either a digest or an entry).

### AIR-11 Tutorial-default compose and Dockerfile
- **Source:** [OWASP API8:2023 security misconfiguration](https://owasp.org/API-Security/editions/2023/en/0xa8-security-misconfiguration/)
- **Stack:** the base file sets `cap_drop: ALL`, `no-new-privileges`, an `internal: true` network, only Caddy publishing ports. An assistant adds `ports: "5432:5432"` to keycloak-db or valkey "for debugging", `privileged: true`, `user: root`, a docker.sock mount, `cap_add`, or puts a new service on the `edge` network.
- **Caught by:** checkov, trivy config and hadolint for the generic checks. **Custom** `test_air_11_compose_invariants` (resolved `docker compose config --format json` for each overlay): only `caddy` (and `mailpit` in dev) has `ports`; every other service has no `ports` and is not on `edge`; every service has `cap_drop: [ALL]` and `no-new-privileges` or an explicit allow-list entry; no `privileged`, no `network_mode: host`, no docker.sock bind, no `cap_add` without a reason.

### AIR-12 Trusting X-Forwarded-* and identity headers
- **Source:** [CWE-348](https://cwe.mitre.org/data/definitions/348.html)
- **Stack:** `auth.py` trusts `x-auth-request-user`; that holds only because Caddy strips and re-sets it and nothing else can reach the api. Failure modes: uvicorn `--forwarded-allow-ips="*"` or `--proxy-headers` added to the CMD; Caddy `trusted_proxies` widened from `static`; the api publishing a port; `oauth2-proxy.cfg` `reverse_proxy = true` with a wider `trusted_proxy_ips`; a new route reading `X-Forwarded-For` for rate limiting or logging; the `request_header -X-...` strip list losing an entry; a second place that sets `X-Auth-Request-*`.
- **Caught by (custom):** `test_air_12_header_trust` greps `api/app` for `x-forwarded`, `x-real-ip`, `forwarded` reads; semgrep `air-12-forwarded-header-read`; Caddyfile test that `trusted_proxies static` is present, that `request_header -X-Auth-Request-User` and `-X-Auth-Request-Email` strips exist, and that `copy_headers` lists exactly the three allowed headers, none renamed; Dockerfile test that the uvicorn CMD has no `--forwarded-allow-ips` and no `--proxy-headers`. Runtime proof stays in `tests/edge/test_edge_spoof.py`.

### AIR-13 JWT alg none / verification off
- **Source:** [CWE-347](https://cwe.mitre.org/data/definitions/347.html)
- **Stack:** the design deliberately has no bearer path. An assistant "adding auth" may import PyJWT or jose and decode with `verify_signature=False`, `algorithms=["none"]`, or no algorithms list.
- **Caught by:** off-the-shelf: semgrep `python.jwt` rules and bandit B105/B106 partly. **Custom** `test_air_13_no_jwt_in_api`: `api/requirements.txt` has no jwt/jose/authlib package and `api/app` has no `jwt` import, unless an allow-list entry exists with a reason and an expiry (a real change in design, needs a design-doc update).

### AIR-14 Secrets and PII in logs
- **Source:** [CWE-532](https://cwe.mitre.org/data/definitions/532.html)
- **Stack:** the api runs with `--no-access-log`; an assistant adds `logging.info(request.headers)` or `print(settings)` while debugging (settings can include files-as-secrets values); Caddy `log { format json }` with header logging enabled; oauth2-proxy `request_logging` / `auth_logging` options; Keycloak `--log-level=DEBUG`. Veracode measured 88% failure on log-injection defence.
- **Caught by (custom):** semgrep `air-14-log-sensitive` (logging or printing `request.headers`, `settings`, `os.environ`, anything named `*secret*|*token*|*password*|*cookie*`); `test_air_14_no_header_logging` over the Caddyfile (no `log` block with header capture unless `log_credentials` absent and redaction is documented), compose (`--log-level` not DEBUG/TRACE in staging/prod) and the oauth2-proxy config. Add a runtime test that a request carrying a canary `Authorization` and cookie value leaves no canary in container logs.

### AIR-15 Caddy auth-edge regression
- **Source:** [CWE-306 missing authentication](https://cwe.mitre.org/data/definitions/306.html)
- **Stack:** `caddy/Caddyfile`. The edge is a single ordered `route` per path. The ways an assistant breaks it: a new `handle` that proxies to the api without `forward_auth`; reordering so `forward_auth` runs before the CSRF `respond`; removing `route {}` (Caddy then reorders directives); a `handle /api/public/*` before `/api/*`; opening `/auth/admin` or `/auth/realms/master` (restricting these is planned hardening); `admin off` removed; `reverse_proxy` to `keycloak:8080` for a wider prefix; `skip_install_trust` or `default_sni` altered; `@badhost` pin dropped; `tls` snippets switched to `tls internal` in prod.
- **Caught by:** `caddy validate` run in the pinned caddy image (syntax and provisioning; the Caddy docs state that it provisions the config without starting it, [command line](https://caddyserver.com/docs/command-line#caddy-validate)), then **custom** `tests/config/test_caddy_config.py` that runs `caddy adapt --pretty` to JSON and asserts on the adapted routes (not on text): every route whose upstream dial is `api:8000` is inside a subroute containing a `forward_auth`-derived `reverse_proxy` to `oauth2-proxy:4180` that precedes it; no route upstream to `api` or `web` exists outside the Host pin; `admin` is disabled; `trusted_proxies` is static and empty; the Host pin and catch-all 421 exist; `/auth/admin*` and `/auth/realms/master*` are blocked or the TODO is still present (a test that xfails with strict mode, so closing it flips it); no `skip_auth`-like matcher exists. Also assert the adapted config in prod mode has no `tls internal` and `auto_https` is not `off`.

### AIR-16 oauth2-proxy bypass or weakened options
- **Source:** [oauth2-proxy configuration overview](https://oauth2-proxy.github.io/oauth2-proxy/configuration/overview/)
- **Stack:** `oauth2-proxy/oauth2-proxy.cfg` already documents the dangerous options as absent (three 9.1 bypasses). The ways an assistant breaks it: `skip_auth_regex`, `skip_auth_routes`, `skip_auth_preflight`, `api_routes`, `trusted_ips` (bypasses authentication for those addresses), `email_domains` left at `*` while registration is open (see AIR-17), `insecure_oidc_allow_unverified_email = true`, `cookie_secure = false`, `cookie_samesite = "none"`, `cookie_httponly = false`, removing the `__Host-` prefix or adding `cookie_domains`, `set_authorization_header`/`pass_access_token = true` (tokens would reach the api), `whitelist_domains` widened, `code_challenge_method` dropped, `skip_provider_button`, `session_store_type = "cookie"` (loses revocability), `silence_ping_logging`.
- **Caught by (custom):** `tests/config/test_oauth2_proxy_config.py` parses the cfg (TOML) plus the compose `OAUTH2_PROXY_*` env and asserts: forbidden keys absent (list above); required values exact (`cookie_secure=true`, `cookie_httponly=true`, `cookie_samesite="lax"`, `cookie_name` starts `__Host-`, `session_store_type="redis"`, `code_challenge_method="S256"`, `pass_access_token=false`, `set_authorization_header=false`, `pass_authorization_header=false`, `insecure_oidc_allow_unverified_email=false`, `reverse_proxy=true` only while `trusted_proxy_ips` is a private range); `OAUTH2_PROXY_WHITELIST_DOMAINS` does not start with `.` or contain `*`; any secret appears only as `*_FILE` or comes from `/run/secrets`. The existing `/oauth2/auth` behaviour test in the edge suite remains the runtime proof.

### AIR-17 Keycloak realm weakening
- **Source:** [Keycloak server administration guide](https://www.keycloak.org/docs/latest/server_admin/)
- **Stack:** `keycloak/realm-corroborate.json`. Today: `sslRequired` from env (default `external`), `registrationAllowed: true` with `verifyEmail: true`, brute-force protection on, `editUsernameAllowed: false`, one confidential client with an exact redirect URI and `directAccessGrantsEnabled: false`, `webOrigins: []`. The ways an assistant breaks it: `sslRequired: "none"`; `redirectUris: ["*"]` or `https://${PUBLIC_HOSTPORT}/*`; `publicClient: true`; `implicitFlowEnabled`/`directAccessGrantsEnabled: true`; `webOrigins: ["*"]`; `verifyEmail: false` (with `email_domains = ["*"]` in oauth2-proxy this lets anyone register an unverified identity); `bruteForceProtected: false`; weakening `passwordPolicy` below 12; token lifespans stretched; `registrationEmailAsUsername: true` (breaks the immutable-username assumption in the Caddyfile); `accessCodeLifespan`; re-enabling features that compose disables; exposing the master realm.
- **Caught by:** **keycloak-config-cli `--import.validate`** ([adorsys/keycloak-config-cli](https://github.com/adorsys/keycloak-config-cli)) in a pinned container against a throwaway Keycloak to prove the file imports; then **custom** `tests/config/test_keycloak_realm.py` (pure JSON, no container) asserting the invariants above: exact `redirectUris` equals `["https://${PUBLIC_HOSTPORT}/oauth2/callback"]`; `webOrigins` empty; client confidential and `directAccessGrantsEnabled`, `implicitFlowEnabled`, `serviceAccountsEnabled` false; `verifyEmail`, `bruteForceProtected`, `editUsernameAllowed=false` as stated; `accessTokenLifespan <= 300`; `passwordPolicy` includes `length(12)`; no literal secret (`secret` is `${...}`); no user with credentials in the file; `sslRequired` is `${KC_SSL_REQUIRED}`, and the compose prod overlay must set it to `all` or document why `external` is needed (the in-compose comment already explains the back-channel). Also check compose: `--features-disabled` list not shrunk (keep as an expected-subset test), `--hostname` is https, no `start-dev`.

### AIR-18 State-changing route outside the CSRF gate
- **Source:** [CWE-352](https://cwe.mitre.org/data/definitions/352.html)
- **Stack:** the CSRF gate (custom header plus exact Origin, then forward_auth) is inside `handle /api/*` only. A new `handle /upload/*` or a route added to `/oauth2/*` or a webhook outside `/api` has none. Cookie is SameSite=lax, which is not enough alone.
- **Caught by (custom):** in the adapted Caddy JSON test (AIR-15): every route that reaches `api:8000` carries both the `X-Requested-With` and `Origin` matchers for `POST|PUT|PATCH|DELETE`; semgrep `air-18-mutating-route-prefix` flags `@app.post|put|patch|delete` on a path not starting `/api/`; edge runtime test posts without the header and with a foreign Origin and expects 403 for each mutating verb on a sample route.

### AIR-19 XSS sinks in the web app
- **Source:** [CWE-79](https://cwe.mitre.org/data/definitions/79.html) (Veracode: 86% of relevant samples undefended, [report](https://www.veracode.com/resources/genai-code-security-report/))
- **Stack:** `web/src` (React 19). Corroborate renders user contributions and evidence excerpts, so `dangerouslySetInnerHTML`, `innerHTML`, `document.write`, unsanitised markdown renderers, `href={userValue}` with `javascript:`, and `target="_blank"` without `rel="noopener"` are the risks. The CSP (`script-src 'self'`) is the second line.
- **Caught by:** eslint-plugin-security ([repo](https://github.com/eslint-community/eslint-plugin-security)) for `detect-eval-with-expression`, `detect-non-literal-regexp`, `detect-unsafe-regex`, plus `react/no-danger`, `react/jsx-no-target-blank` and `react/jsx-no-script-url` (eslint-plugin-react), and semgrep p/react / p/typescript (already in `semgrep.sh`). Off-the-shelf; add the eslint config in `web/` and make the lint step part of the static suite.

### AIR-20 Unvalidated input, path traversal, untyped bodies
- **Source:** [CWE-22](https://cwe.mitre.org/data/definitions/22.html)
- **Stack:** new endpoints taking `body: dict`, `request.json()` directly, or building file paths from request values; evidence-pointer endpoints (design doc 02) that resolve a path or URL from input; open-redirect parameters near `/oauth2/start?rd=`.
- **Caught by:** off-the-shelf: ruff `S`, `ANN`, mypy `--strict`, semgrep p/python path traversal. **Custom** `air-20-untyped-body`: a route parameter annotated `dict`, `Any`, or `Request` used for `.json()` without a Pydantic model; `test_air_20_models_forbid_extra` requires every request model to set `extra="forbid"`.

### AIR-21 Verbose errors leaking internals
- **Source:** [CWE-209](https://cwe.mitre.org/data/definitions/209.html)
- **Stack:** `HTTPException(detail=str(e))`, returning tracebacks or settings, a global exception handler that echoes the exception, Keycloak errors passed through.
- **Caught by (custom):** semgrep `air-21-exception-in-response` (`detail=str(...)`, `traceback.format_exc()` in a return value, `repr(exc)` in a response); pytest `test_air_21_errors_are_generic` forces an internal error through a test-only route and asserts the body is `{"detail": "..."}` with a fixed string and no path or module names.

### AIR-22 CSP and header weakening
- **Source:** [CWE-1021 clickjacking](https://cwe.mitre.org/data/definitions/1021.html)
- **Stack:** the Caddyfile sets a strict CSP, HSTS (value from env), `X-Frame-Options DENY`, COOP and CORP. An assistant "fixes" a console error by adding `'unsafe-inline'`, `'unsafe-eval'`, `*`, `data:` in `script-src`, or by deleting `frame-ancestors 'none'`; or sets `HSTS_VALUE` to a tiny max-age in prod.
- **Caught by (custom):** extend the existing `tests/edge/test_edge_headers.py` with a static check on the Caddyfile and the adapted JSON: `script-src 'self'` exact; no `unsafe-`, no bare `*`; `frame-ancestors 'none'`; `base-uri 'none'`; required headers present on the `@app` matcher; and a prod-overlay check that `HSTS_VALUE` max-age is at least 15552000.

### AIR-23 Environment mixing
- **Source:** [Replit database deletion, Fortune](https://fortune.com/2025/07/23/ai-coding-tool-replit-wiped-database-called-it-a-catastrophic-failure/)
- **Stack:** base compose plus dev/staging/prod overlays with separate project names and secrets sources. Failure modes: the staging/prod overlay referencing `.env` dev secrets or the dev secret directory; the same volume or database name across environments; mailpit (dev only) leaking into prod; `APP_ENV` missing; `ALLOWED_HOSTS` carrying `localhost` (already rejected by `config.py`); destructive scripts that default to the production target.
- **Caught by (custom):** `test_air_23_overlay_isolation` over resolved compose config: staging/prod secrets come from `./secrets/<env>/` only; project `name` differs per overlay; `APP_ENV` is set explicitly; no `mailpit` outside dev; volumes are env-scoped. A scripts lint: any script under `scripts/` that runs `down -v`, `volume rm`, `DROP`, or `rm -rf` must require an explicit `--env` argument and refuse prod without a confirmation flag (semgrep `air-23-destructive-default`, shell rule).

### AIR-24 Dependency range drift and lockfile bypass
- **Source:** [CWE-1104 unmaintained/untrusted components](https://cwe.mitre.org/data/definitions/1104.html)
- **Stack:** `api/requirements.txt` is `==` pinned; `web/package.json` is exact. An assistant adds `>=`, `^`, `~`, `latest`, `git+https://`, a URL tarball, `--extra-index-url`, `npm install` instead of `npm ci`, or `pip install` of an unlisted tool in a Dockerfile. Dependency confusion needs an extra index.
- **Caught by (custom):** `test_air_24_pins`: requirements lines match `^[A-Za-z0-9_.-]+==[^=<>~ ]+$` (no URLs, no `-e`, no `--index-url|--extra-index-url`); `package.json` versions match exact semver; `package-lock.json` exists and all resolved URLs use the npm registry host; every Dockerfile `RUN` containing `pip install` has `-r requirements.txt` or `--require-hashes`, and `npm ci` is used, never `npm install`. Later: `pip install --require-hashes`.

### AIR-25 Poisoned agent instructions and skills
- **Source:** [Aikido, agent skills spreading hallucinated npx commands](https://aikido.dev/blog/agent-skills-spreading-hallucinated-npx-commands)
- **Stack:** any agent config checked into the repo (`CLAUDE.md`, `AGENTS.md`, `.cursor/`, skill folders, `Makefile` helpers). A copied skill instructs `npx some-package` or `curl | sh`, or tells the agent to disable checks; also prompt injection through content the agent reads (OWASP LLM01).
- **Caught by (custom, policy):** semgrep `air-25-pipe-to-shell` and `air-25-npx-unlisted` (grep for `curl|wget ... | sh|bash` and `npx <name>` in text files) feeding AIR-01's existence check; human review of any file that instructs an agent, noted in the PR template. There is no off-the-shelf tool.

---

## 5. Tool survey

Verified by GitHub API on 2026-12-21: all listed repos are not archived and had a push within the last three weeks unless noted.

### Caddyfile linting
| Tool | State | Verdict |
|---|---|---|
| `caddy fmt --diff` | Built in; formatting only. | Use in CI to keep the file normalised. |
| `caddy adapt --pretty` | Built in; emits JSON and warnings to stderr. | Use as the input for the structural tests (AIR-15/18/22). |
| `caddy validate` | Built in; loads and provisions without starting; stronger than adapt. | Use. Run in the same pinned `caddy:2.11.9-alpine@sha256:...` image as compose, with dummy env values. |
| Dedicated security linter | None found; the search turned up only the built-ins above. | Do not wait for one. The adapted-JSON pytest is the guard. |

### Keycloak realm checking
| Tool | State | Verdict |
|---|---|---|
| [keycloak-config-cli](https://github.com/adorsys/keycloak-config-cli) (adorsys) | Maintained (pushed 2026-12-19); `--import.validate` flag exists (changelog 4.7.0). It validates the configuration and imports it into a running Keycloak, so it needs a throwaway Keycloak container. | Use as the "does it import" check in CI. It is not a security audit. |
| Keycloak's own `--import-realm` | Already used at boot; fails on malformed JSON. | Same job, later in the pipeline. |
| Dedicated realm security audit tool | None found with real adoption. | Custom JSON invariant test (AIR-17) is the guard. Keep it pure JSON so it runs without Docker. |

### oauth2-proxy config validation
| Tool | State | Verdict |
|---|---|---|
| oauth2-proxy itself (`--config` at start, fails fast on bad config; [repo](https://github.com/oauth2-proxy/oauth2-proxy), pushed 2026-12-20) | Maintained. No standalone lint or dry-run command was found. | Run it in the test container with dummy env and assert it starts and `/ping` answers. |
| Third-party linters | None found. | Custom TOML test (AIR-16). Re-check when bumping the proxy image; watch its security advisories for new bypass classes. |

### Hallucinated-dependency detection
| Tool | State | Verdict |
|---|---|---|
| [GuardDog](https://github.com/DataDog/guarddog) (Datadog) | Maintained (pushed 2026-12-04). Heuristic scan of PyPI/npm packages for malware indicators, including metadata checks (typosquat, new maintainer, empty description). | Use as a second pass on *newly added* packages in CI. Not an existence check. |
| [OSV malicious-package feed](https://github.com/ossf/malicious-packages) via osv-scanner | Maintained; osv-scanner pushed on 2026-12-21. Already in `run-all.sh`. | Keep. Covers known-bad names only; a fresh squat is not in it. |
| [pip-audit](https://github.com/pypa/pip-audit) | Maintained. Known vulnerabilities, not malware or existence. | Keep (already used). |
| `npm audit signatures` ([docs](https://docs.npmjs.com/about-registry-signatures)) | Built in. Verifies registry signatures and provenance. | Add to `npm-audit.sh`. |
| [npq](https://github.com/lirantal/npq) | Maintained (2026-12-10). Pre-install checks of age, downloads, provenance, install scripts. | Optional dev-machine guard; not CI. |
| [Socket](https://github.com/SocketDev/socket-cli) and [Aikido SafeChain](https://github.com/AikidoSec/safe-chain) | Maintained, but they need vendor accounts or a service. | Do not adopt (no paid services or new vendors). Revisit if the free tiers prove enough. |
| A dedicated slopsquatting checker | None with adoption found; the Socket glossary and Aikido posts describe the attack only. | Build `deps-exist` (AIR-01): existence, age, edit-distance and repo-link checks against the registry JSON APIs. Small, pinned, docker-run. |

### Static scanners already in the repo, and what to add
| Tool | Add or extend |
|---|---|
| ruff | Enable `S` (bandit rules), `B`, `BLE`, `E722`, `TRY`, `G` in `api/pyproject.toml`; mypy `--strict` for `api/app`. |
| bandit | Keep (in `run-all.sh`); mostly overlaps ruff `S`, no need to extend. |
| eslint-plugin-security | New; `web/eslint.config.js` with `security` and `react` plugins (AIR-19). |
| semgrep | Keep registry packs; add `--config .semgrep/ai-patterns.yml` to `tests/scripts/static/semgrep.sh`, and a `semgrep --test` fixture directory `.semgrep/tests/` so each `air-NN-*` rule has a passing and a failing sample. Note `.semgrepignore` excludes `tests/` and `docs/`, so fixtures live under `.semgrep/tests/` with a negated pattern. |
| gitleaks | Keep; add the custom rules in AIR-02. |
| trivy config / checkov | Add `trivy config` (pinned image already in `lib.sh`) to the static suite for Dockerfile and compose misconfiguration; checkov ([repo](https://github.com/bridgecrewio/checkov), maintained) as a second opinion, pinned by digest, with every skip carrying reason and expiry. Run only one of the two in CI to avoid duplicate noise; trivy is already present, so prefer it and use checkov only for compose rules trivy lacks. |

## 6. Acceptance criteria

1. Every row marked **custom** in section 3 has either a semgrep rule `air-NN-*` or a pytest test `test_air_NN_*` (or a config test file named in its section).
2. Every semgrep rule has a fixture with one hit and one clean sample under `.semgrep/tests/`.
3. Every guard fails on a mutation of the real file (one setting is flipped, such as `skip_auth_regex = "/"` or `sslRequired: "none"`, and the guard must turn red), then restored.
4. No ignore without `reason:` and `expires:`; `check-ignores.sh` passes.
5. New scanner images are pinned by digest in `lib.sh` style.
6. No link in this document is added or kept without a successful fetch.

---

## Verification (2026-12-21)

Full `tests/scripts/static/run-all.sh` on `ai-assisted`, then the guards proved to bite by deliberately breaking a throwaway copy under `/tmp` (never the tracked tree). Each broke red and the clean tree was green:

| Guard | Deliberate bad change | Result |
|---|---|---|
| semgrep `air-04-cors-wildcard` | `CORSMiddleware(allow_origins=["*"], allow_credentials=True)` appended to a copy of `api/app/main.py` | clean copy rc 0; mutated copy rc 1, rule fired |
| `caddy.sh` | `forward_auth` block commented out of a Caddyfile copy (`CADDYFILE=` override) | rc 1: `expected exactly one forward_auth`, `api reached without a preceding forward_auth` (all 3 envs) |
| `oauth2-proxy.sh` | `skip_auth_routes` added and `cookie_secure=false` in a cfg copy (`OAUTH2_PROXY_CFG=`) | rc 1: `auth-bypass/weakening options set: ['skip_auth_routes']`, `cookie_secure` assert (note: the proxy itself still starts and returns 401 on this cfg, so only the pytest layer catches it) |
| keycloak realm pytest | `bruteForceProtected=false`, `sslRequired=none`, implicit flow on, `redirectUris=["*"]` in a realm copy | 4 failed, 23 passed |
| `deps-exist` | `fastapi-auth-helpers-ng==1.0.0` (nonexistent) added to a copy of `requirements.txt` | rc 1: `FAIL [missing] ... 404` |

## Open issues

The `email_domains` policy in the oauth2-proxy configuration is undecided (AIR-17, tracked by an xfail test). No entry in `OPEN-DECISIONS.md` is specific to this document.
