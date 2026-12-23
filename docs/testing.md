# Testing

All commands run from the repository root. `make help` lists the targets. Scanners and API tests run in Docker; the
web tests need Node.

## Commands

| Purpose | Command |
|---|---|
| API unit tests | `make test-api` (= `tests/scripts/test.sh`) |
| Web typecheck, tests and build | `make test-web` |
| Both | `make test-unit` |
| Config invariants | `make test-config` |
| Planned-feature (xfail) tests | `pytest -c tests/api/pytest.ini -m planned -rx tests/api tests/edge` (add `--runxfail` to see why they fail) |
| Smoke login and edge suite on a throwaway instance | `make test-edge-stack` |
| Edge suite against the development stack | `make up-dev`, `tests/scripts/export-ca.sh`, `make test-edge` |
| Edge suite with a session cookie (runs the cookie-dependent tests) | `EDGE_SESSION_COOKIE=name=value tests/scripts/test.sh --edge` |
| Smoke login against the development stack | `tests/scripts/seed-test-user.sh && tests/scripts/smoke-login.sh` |
| Every gating live suite, one after another | `make test-live` |
| The scan scripts fail closed | `make test-scan-gates` |
| All scanners and lint gates | `make static` (`FAIL_ON=LOW\|MEDIUM\|HIGH\|CRITICAL`; output in `$STATIC_OUT`, default `/tmp/corroborate-static`) |
| One scanner | `make scan-pip scan-npm scan-osv scan-images lint-docker sast-bandit sast-semgrep secrets`, or `tests/scripts/static/run-all.sh --only <tool>` |
| Render all three environments without starting a stack | `make compose-config` |

## Live suites

Each target builds its own throwaway instance (project name, ports, volumes and secrets of its own), runs, and removes
it. The development stack and its `.env` are not used. Host requirements are in
[`tests/stack/README.md`](../tests/stack/README.md); the backup test also needs `gpg`. The times are single local runs
on a 44-core host with warm image caches, instance included; a hosted runner is slower.

| Target | Covers | Time |
|---|---|---|
| `make test-live-stack` | the instance helper | 1 min |
| `make test-live-identity` | account ids come from the Keycloak `sub` | 2 min |
| `make test-live-network` | network isolation between services | 3 min |
| `make test-live-keycloak` | Keycloak version and enabled features | 1 min |
| `make test-live-permissions` | role x route table through the edge | 3 min |
| `make test-live-admin` | administration not public; `master` hardening | 6 min |
| `make test-live-limits` | rate, size and time limits with the shipped values | 2.5 min |
| `make test-live-alerts` | login-failure and privileged-access alerts (tests run in order) | 8 min |
| `make test-live-rotate` | secret rotation | 6 min |
| `make test-backup` | encrypted backup and restore, two instances | 3.5 min |
| `make test-live-upgrade` | Keycloak upgrade rehearsal on a copied volume (needs full git history) | 4 min |
| `make test-live-accounts-core` | identical responses, lockout, cookies, sessions, one-time codes, passkey in a browser | 5 min |
| `make test-live-accounts-recovery` | reset, password and email change, Remember Me, sign out everywhere, realm settings | 8 min |
| `make test-live-accounts-passkey` | moderator and admin passkey rules | 7 min |
| `make test-live-timing` | login and reset response times; a measurement, outside `test-live` and CI ([method](../tests/live/accounts/README.md)) | 3 min |

One after another the gating targets take about an hour. Separate targets can run side by side on separate instances,
but creating and removing instances changes the host's networks, which can interrupt the browser test. To run one
file against an instance that is already up: `STACK_ENV=<env file> tests/stack/run-live.sh tests/stack/<file>`.

## Suites

- **API unit tests** (`tests/api/`) need no network and run during `docker build --target test`. The image builds
  from `./api`, so `tests/` is passed as a named build context (`--build-context tests=tests`).
- **Config invariants** (`tests/config/`) check the Caddy, oauth2-proxy, Keycloak, network and alerting configuration
  through `tests/scripts/static/caddy.sh`, `oauth2-proxy.sh`, `keycloak.sh` and `compose.sh`. `test_ratelimit.py` and
  `test_supply_chain.py` run with `pytest tests/config/<file>` (PyYAML needed for the latter).
- **Edge suite** (`tests/edge/`) sends spoofed and hostile requests to the public edge of a running stack and fails
  if the edge is unreachable.
- **Smoke test** (`tests/scripts/smoke-login.sh`) maps `corroborate.test` to `127.0.0.1` itself and verifies TLS
  against the exported CA. It checks unauthenticated and spoofed-header refusals, CSRF refusals, the SPA, login,
  `/api/me`, cookie attributes, logout from both sessions, and self-registration with email verification
  (`SMOKE_REGISTER=0` skips the last). Each registration run leaves a `smoke<hex>` user in Keycloak.
- **Live suites** (`tests/stack/`, `tests/live/`, `tests/backup/`): the targets above. A new live file in
  `tests/stack/` is added to a `make` target and to the job matrix in `ci.yml`, or neither runs it.
- **Web tests** (`tests/web/`) use Vitest and Testing Library.
- **Static analysis** is described in [`tests/scripts/static/README.md`](../tests/scripts/static/README.md).

## Access rules

A new API route declares who may call it (`@declare(...)`, `api/app/access.py`) and gets a row in
`tests/api/access_matrix.py` naming every role. The unit run fails otherwise. The live counterpart is
`make test-live-permissions`.

## Planned-feature tests

Tests marked `planned` encode behaviour that the design describes and the code does not yet provide. They are strict
xfails: they fail today and turn red when the feature lands, at which point the marker is removed. They are a to-do
list, not coverage, and are not counted in a pass rate. The index is [`tests/PLANNED.md`](../tests/PLANNED.md).
`tests/config/` also marks known gaps as `xfail` with a reason and an expiry date, after which they fail.

## Continuous integration

| Workflow | Runs | Content |
|---|---|---|
| `ci.yml` | pull requests; pushes to `dev`, `staging`, `main` | API tests, web checks, compose rendering, config invariants, one job per gating live target |
| `edge.yml` | pull requests; pushes to `staging` and `main`; manual | smoke login and edge suite on a throwaway instance |
| `lint.yml` | pull requests to `main` and `dev`, pushes to `main` and `ai-assisted`, excluding documentation-only changes | lint gates |
| `static.yml` | pushes to `dev`, `staging`, `main`; weekly; manual | full scanner sweep |

Branch filters are defined in each file under `.github/workflows/`. No workflow deploys anywhere, and no repository
secrets are needed.

## Limitations

- On GitHub only the lint workflow has been run so far; the other workflows are untested there.
- The development stack has a fixed Compose project name and fixed host ports (8443, 8025). Running `docker compose
  up` from a second checkout on the same host recreates the first stack's containers. A second stack needs a
  different project name and different ports.
- The registration path of the smoke test expects the mail link on `corroborate.test:8443`.
- Passkey enrolment in a real browser is covered with a virtual authenticator, not a hardware key.
- The login and reset timing group is not part of the gate.
- Staging and production are checked from rendered configuration only.
- The semgrep registry rules are fetched at run time and need network access.
