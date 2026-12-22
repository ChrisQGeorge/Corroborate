#!/usr/bin/env bash
# Headless full-flow login smoke test against the PUBLIC edge (https://corroborate.test:8443 -> 127.0.0.1, TLS verified
# against ./caddy-root-ca.crt, no -k, no /etc/hosts entry needed). Needs: stack up, tests/scripts/seed-test-user.sh run.
# Exit 0 only if every check passes. SMOKE_REGISTER=0 skips the self-registration/Mailpit path.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."  # repo root
[[ -f .env ]] || { echo "FAIL: .env missing (run scripts/init-secrets.sh)"; exit 1; }
[[ -f caddy-root-ca.crt ]] || tests/scripts/export-ca.sh >/dev/null
set -a; . ./.env; set +a
exec python3 -I tests/scripts/smoke_login.py
