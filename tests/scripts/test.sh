#!/usr/bin/env bash
# Usage: tests/scripts/test.sh          unit tests (docker build --target test; runs pytest in the image)
#        tests/scripts/test.sh --edge   edge spoof tests against the PUBLIC edge (stack must be up; fails closed)
# Edge env: EDGE_URL, EDGE_RESOLVE_IP (default 127.0.0.1), EDGE_CA (default ./caddy-root-ca.crt), EDGE_SESSION_COOKIE
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."  # repo root
if [[ "${1:-}" == "--edge" ]]; then
  docker build -q --target test --build-context tests=tests -t corroborate-api-test api >/dev/null
  CA="${EDGE_CA:-$PWD/caddy-root-ca.crt}"
  [[ -f "$CA" ]] || { echo "FAIL: CA not found at $CA (run tests/scripts/export-ca.sh)"; exit 1; }
  exec docker run --rm --network host -v "$CA":/ca.crt:ro -e EDGE_CA=/ca.crt -e EDGE_REQUIRED=1 \
    -e EDGE_URL="${EDGE_URL:-https://corroborate.test:8443}" -e EDGE_RESOLVE_IP="${EDGE_RESOLVE_IP:-127.0.0.1}" \
    -e EDGE_SESSION_COOKIE="${EDGE_SESSION_COOKIE:-}" \
    corroborate-api-test python -m pytest -q -c tests/api/pytest.ini -m edge -o addopts="" tests/edge
fi
docker build --target test --progress=plain --build-context tests=tests -t corroborate-api-test api 2>&1 | grep -E 'passed|failed|error|ERROR' || true
docker build -q --target test --build-context tests=tests -t corroborate-api-test api >/dev/null && echo "unit tests: PASS"
