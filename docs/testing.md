# Testing

All commands run from the repository root. `make help` lists the targets. Scanners and API tests run in Docker; the
web tests need Node.

## Commands

| Purpose | Command |
|---|---|
| API unit tests | `make test-api` (= `tests/scripts/test.sh`) |
| Web typecheck, tests and build | `make test-web` |
| Both | `make test-unit` |
| Planned-feature (xfail) tests | `pytest -c tests/api/pytest.ini -m planned -rx tests` (add `--runxfail` to see why they fail) |
| Edge suite | `make up-dev`, `tests/scripts/export-ca.sh`, `make test-edge` |
| Edge suite with a session cookie (runs the cookie-dependent tests) | `EDGE_SESSION_COOKIE=name=value tests/scripts/test.sh --edge` |
| Smoke login | `tests/scripts/seed-test-user.sh && tests/scripts/smoke-login.sh` |
| All scanners and lint gates | `make static` (`FAIL_ON=LOW\|MEDIUM\|HIGH\|CRITICAL`; output in `$STATIC_OUT`, default `/tmp/corroborate-static`) |
| One scanner | `make scan-pip scan-npm scan-osv scan-images lint-docker sast-bandit sast-semgrep secrets`, or `tests/scripts/static/run-all.sh --only <tool>` |
| Render all three environments without starting a stack | `make compose-config` |

## Suites

- **API unit tests** (`tests/api/`) need no network and run during `docker build --target test`. The image builds
  from `./api`, so `tests/` is passed as a named build context (`--build-context tests=tests`).
- **Config invariants** (`tests/config/`) check the Caddy, oauth2-proxy and Keycloak configuration and run through the
  per-tool scripts `tests/scripts/static/caddy.sh`, `oauth2-proxy.sh` and `keycloak.sh`.
- **Edge suite** (`tests/edge/`) sends spoofed and hostile requests to the public edge of a running stack and fails
  if the edge is unreachable.
- **Smoke test** (`tests/scripts/smoke-login.sh`) maps `corroborate.test` to `127.0.0.1` itself and verifies TLS
  against the exported CA. It checks unauthenticated and spoofed-header refusals, CSRF refusals, the SPA, login,
  `/api/me`, cookie attributes, logout from both sessions, and self-registration with email verification
  (`SMOKE_REGISTER=0` skips the last). Each registration run leaves a `smoke<hex>` user in Keycloak.
- **Web tests** (`tests/web/`) use Vitest and Testing Library.
- **Static analysis** is described in [`tests/scripts/static/README.md`](../tests/scripts/static/README.md).

## Access rules

A new API route declares who may call it (`@declare(...)`, `api/app/access.py`) and gets a row in
`tests/api/access_matrix.py` naming every role. The unit run fails otherwise. The live counterpart is
`tests/stack/stack.sh run --file tests/stack/relaxed-limits.yml -- tests/stack/run-live.sh tests/stack/test_permissions_live.py`.

## Planned-feature tests

Tests marked `planned` encode behaviour that the design describes and the code does not yet provide. They are strict
xfails: they fail today and turn red when the feature lands, at which point the marker is removed. They are a to-do
list, not coverage, and are not counted in a pass rate. The index is [`tests/PLANNED.md`](../tests/PLANNED.md).
`tests/config/` also marks known gaps as `xfail` with a reason and an expiry date, after which they fail.

## Continuous integration

| Workflow | Runs | Content |
|---|---|---|
| `ci.yml` | pull requests; pushes to the integration branches | API tests, web checks, compose rendering |
| `lint.yml` | pull requests and pushes to `main` and `ai-assisted`, excluding documentation-only changes | lint gates |
| `static.yml` | pushes, weekly, manual | full scanner sweep |
| `edge.yml` | pushes to `staging` and `main`, manual | dev stack in the runner, edge suite |

Branch filters are defined in each file under `.github/workflows/`. No workflow deploys anywhere, and no repository
secrets are needed.

## Limitations

- On GitHub only the lint workflow has been run so far; the other workflows are untested there.
- The development stack has a fixed Compose project name and fixed host ports (8443, 8025). Running `docker compose
  up` from a second checkout on the same host recreates the first stack's containers. A second stack needs a
  different project name and different ports.
- The registration path of the smoke test expects the mail link on `corroborate.test:8443`.
- Passkey and TOTP enrolment are not automated.
- The semgrep registry rules are fetched at run time and need network access.
