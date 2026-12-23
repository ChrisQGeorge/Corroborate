#!/usr/bin/env bash
# Headless full-flow login smoke test against the PUBLIC edge (https://corroborate.test:8443 -> 127.0.0.1, TLS verified
# against ./caddy-root-ca.crt, no -k, no /etc/hosts entry needed). Needs: stack up, tests/scripts/seed-test-user.sh run.
# Exit 0 only if every check passes. SMOKE_REGISTER=0 skips the self-registration/Mailpit path.
# ENV_FILE=<file> targets an isolated instance (tests/stack/README.md).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."  # repo root
ENV_FILE="${ENV_FILE:-./.env}"; [[ "$ENV_FILE" == */* ]] || ENV_FILE="./$ENV_FILE"
[[ -f "$ENV_FILE" ]] || { echo "FAIL: $ENV_FILE missing (run scripts/init-secrets.sh)"; exit 1; }
set -a; . "$ENV_FILE"; set +a
[[ -f "${EDGE_CA:-caddy-root-ca.crt}" ]] || tests/scripts/export-ca.sh >/dev/null
exec python3 -I tests/scripts/smoke_login.py
