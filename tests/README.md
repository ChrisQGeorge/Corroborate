# tests/

| Path | What |
|---|---|
| `tests/api/` | API unit tests (`test_*.py`, `planned/`), `pytest.ini`, `requirements-test.txt`. No network; run inside the Docker `test` stage. |
| `tests/api/access_matrix.py` | Role x endpoint table. `test_access_matrix.py` fails for a route without a declared access rule or row. |
| `tests/stack/test_permissions_live.py` | The same table through the edge with real accounts; roles that cannot be created are skipped. |
| `tests/edge/` | Edge-spoof suite (`test_edge_spoof.py`, marker `edge`). Hits the PUBLIC Caddy edge; needs the compose stack up. Skipped by default (`-m "not edge"`). |
| `tests/api/test_ai_guards.py` | AI-code failure-mode guards (route auth walk, CORS, TrustedHost, docs/debug, error leak, header trust, secret defaults; AIR-04/06/09/12/21). Part of the unit run. |
| `tests/config/` | Caddy / oauth2-proxy / Keycloak config invariants (AIR-15/16/17/18/22). Run via `tests/scripts/static/{caddy,oauth2-proxy,keycloak}.sh` (they supply the adapted Caddy JSON and pinned images). |
| `tests/stack/` | Isolated live-stack helper and `test_*_live.py` files ([README](stack/README.md)). |
| `tests/live/accounts/` | Live account behaviour, run in groups ([README](live/accounts/README.md)). |
| `tests/backup/` | Real backup and restore between two throwaway instances. |
| `tests/web/` | Web tests (Vitest and Testing Library), including planned UI cases. |
| `tests/scripts/` | Dev/test-only host tools: `test.sh`, `seed-test-user.sh`, `smoke-login.sh`, `smoke_login.py`, `export-ca.sh`. Run from anywhere; they `cd` to the repo root. |

Environment setup scripts, such as `init-secrets.sh`, are in `scripts/` at the repository root. The full test guide is
[`docs/testing.md`](../docs/testing.md).

## Running
- Unit: `tests/scripts/test.sh` (= `docker build --target test --build-context tests=tests api`).
- Lint gates (ruff, mypy, eslint, semgrep, deps-exist, caddy, oauth2-proxy, keycloak, checkov, trivy-config, api guards): `tests/scripts/static/run-all.sh --only <tool>[,<tool>]`; what each catches is in `tests/scripts/static/README.md`. CI: `.github/workflows/lint.yml`.
- Edge: `tests/scripts/test.sh --edge` (stack up; fails closed if the edge is unreachable).
- Smoke: `tests/scripts/seed-test-user.sh && tests/scripts/smoke-login.sh`.
- Live and backup suites: commands in [`docs/testing.md`](../docs/testing.md).

## Why a named build context
The api image builds from `./api`, so `tests/` is outside it. `--build-context tests=tests` lets the `test` stage `COPY --from=tests`, while the runtime build keeps its tiny context and never sees tests.
