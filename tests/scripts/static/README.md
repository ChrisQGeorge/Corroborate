# Static security scanners

One script per tool, all docker-only (images pinned by digest in `lib.sh`). Run from anywhere:

    tests/scripts/static/run-all.sh [--only pip-audit,trivy-images] [--fail-on HIGH] [--no-build]

Tools (all registered in `run-all.sh`): pip-audit, osv-scanner, npm-audit, trivy-images, hadolint, bandit, semgrep, gitleaks, plus the AI-code gates ruff, mypy, eslint, semgrep-test, deps-exist, caddy, oauth2-proxy, keycloak, checkov, trivy-config, pytest-guards (below).
The default run is everything; CI runs the lint subset (`.github/workflows/lint.yml`) and the full sweep (`static.yml`).
Exit 0 clean at threshold, 1 findings >= `--fail-on` (default HIGH), 2 tool error. Each script appends a markdown
table (finding -> installed -> FIXED-IN -> suggested action) to `$GITHUB_STEP_SUMMARY`, or prints it. Raw JSON: `$STATIC_OUT` (default `/tmp/corroborate-static`).
Config at repo root: `.hadolint.yaml`, `.gitleaks.toml`, `.semgrepignore`, `.trivyignore` (every ignore needs `reason:` + `expires:`; `check-ignores.sh` enforces it).
gitleaks scans the history of the checked-out commit and needs all of it (`fetch-depth: 0` in CI; a shallow clone is a tool error). semgrep pulls its rules (p/python, p/typescript, p/react, p/security-audit) from the registry at run time.

`deps-exist.sh` (AIR-01): hallucinated/slopsquatted dependency gate, pinned python image, stdlib `deps_exist.py`.
FAIL (exit 1): name 404s on PyPI/npm, git/url dependency, bad or expired `deps-allowlist.txt` entry (a 404 can never be allowlisted).
WARN: first release <90d, single/<3 releases, no repo link, npm <500 weekly downloads, typosquat distance to `deps/popular-*.txt`, unpinned `.txt` requirement; `--strict` makes WARN fail.
Off-the-shelf survey: GuardDog is a malware heuristic (not an existence check), osv-scanner already covers known-bad names, `npm audit signatures` misses a fresh squat; this gate sits on top of them.
Unit test (registry mocked, offline): `python3 -I -m unittest discover -s tests/scripts/static/deps -p 'test_*.py'`.

## Lint gates (AI-code failure modes; in run-all.sh)

`ruff.sh` (api: flake8-bandit S, B, BLE, T20, ASYNC, G, TRY, SIM, PL, RUF, PGH, ANN, E/F/I), `mypy.sh` (api: `--strict` + pydantic plugin), `eslint.sh` (web: typescript-eslint recommended-type-checked, eslint-plugin-security, no-unsanitized, react XSS rules, no web-storage/cookie writes).
Config: `api/pyproject.toml`, `web/eslint.config.js` + `web/tsconfig.eslint.json`. Every lint error is HIGH (any finding exits 1); `lint-normalize.py` maps tool output into `summarize.py`'s shape.
The eslint toolchain is `web/lint/` (own lockfile, `npm ci`): typescript-eslint needs the typescript JS API (<6.1) and the app builds with TypeScript 7, so TS 6.0.3 lives there as parser only. eslint is held at 9.x because eslint-plugin-react does not yet declare eslint 10 support.
Ruff/mypy pins sit at the top of their scripts until `lib.sh` absorbs them.

## What each AI-code gate catches (rule ids: `docs/design/08-ai-code-risks.md`)

| step | catches | AIR |
|---|---|---|
| `ruff` | hardcoded secrets/passwords, TLS verify off, string SQL, eval/pickle/shell, blanket/swallowed except, stray print, async misuse | 02 03 05 07 08 14 20 |
| `mypy` | `--strict` typing: untyped bodies/params, Any leaking from input | 20 |
| `eslint` | XSS sinks, unsanitized HTML, web-storage/cookie writes, security plugin, type-checked rules | 19 20 |
| `semgrep` | registry packs plus custom `.semgrep/` rules (`air-NN-*`: CORS, debug/docs, jwt, header trust, error leak, logging) | 04 06 09 12 13 14 21 |
| `semgrep-test` | the custom rules against their fixtures (`ruleid:`/`ok:`), so a rule cannot rot silently | all custom |
| `deps-exist` | hallucinated / slopsquatted / git-url dependencies | 01 24 |
| `caddy` | `caddy fmt`/`validate`/`adapt` per env plus adapted-JSON assertions (auth edge, body limit, redirects, headers, CSRF gate) | 15 18 22 |
| `oauth2-proxy` | pinned image starts on the cfg (typo'd keys abort), anonymous `/oauth2/auth` is 401, security-option test, typo control run | 16 |
| `keycloak` | realm invariants plus real import/readback in the pinned image | 17 |
| `checkov`, `trivy-config` | compose/Dockerfile misconfig: floating tags, root, ports, caps | 10 11 23 |
| `pytest-guards` | `tests/api/test_ai_guards.py` in the api test image: route auth walk, CORS, TrustedHost, docs/debug, error leak, header trust, secret defaults | 04 06 09 12 21 |

Exit contract per step (and for the runner, worst wins): 0 clean, 1 findings, 2 tool error. A scanner that fails or returns something other than its report is a tool error; `python3 -I -m unittest discover -s tests/scripts/static -p 'test_scan_gates.py'` checks this and that a planted token is found (`make test-scan-gates`, also a step of `static.yml`; needs git and docker). Examples: `run-all.sh --only caddy,keycloak`, `--only pytest-guards`.
Known-gap `xfail`s in `tests/config/` carry a reason and an `expires` date; they turn into failures after expiry.
Workflow YAML is checked with `docker run --rm -v "$PWD:/r:ro" -w /r rhysd/actionlint@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667`.
