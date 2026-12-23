#!/usr/bin/env bash
# Usage: tests/scripts/test.sh          unit tests (docker build --target test; runs pytest in the image)
#        tests/scripts/test.sh --edge   edge spoof tests against the PUBLIC edge (stack must be up; fails closed)
# Edge env: EDGE_URL, EDGE_RESOLVE_IP (default 127.0.0.1), EDGE_CA (default ./caddy-root-ca.crt), EDGE_SESSION_COOKIE
#   ENV_FILE=<file> loads an isolated instance's values (tests/stack/README.md); API_TEST_IMAGE names the image.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."  # repo root
if [[ -n "${ENV_FILE:-}" ]]; then
  [[ "$ENV_FILE" == */* ]] || ENV_FILE="./$ENV_FILE"
  set -a; . "$ENV_FILE"; set +a
fi
IMAGE="${API_TEST_IMAGE:-corroborate-api-test}"
if [[ "${1:-}" == "--edge" ]]; then
  docker build -q --target test --build-context tests=tests -t "$IMAGE" api >/dev/null
  CA="${EDGE_CA:-$PWD/caddy-root-ca.crt}"
  [[ -f "$CA" ]] || { echo "FAIL: CA not found at $CA (run tests/scripts/export-ca.sh)"; exit 1; }
  exec docker run --rm --network host -v "$CA":/ca.crt:ro -e EDGE_CA=/ca.crt -e EDGE_REQUIRED=1 \
    -e EDGE_URL="${EDGE_URL:-https://corroborate.test:8443}" -e EDGE_RESOLVE_IP="${EDGE_RESOLVE_IP:-127.0.0.1}" \
    -e EDGE_SESSION_COOKIE="${EDGE_SESSION_COOKIE:-}" \
    "$IMAGE" python -m pytest -q -c tests/api/pytest.ini -m edge -o addopts="" tests/edge
fi
docker build --target test --progress=plain --build-context tests=tests -t "$IMAGE" api 2>&1 | grep -E 'passed|failed|error|ERROR' || true
docker build -q --target test --build-context tests=tests -t "$IMAGE" api >/dev/null && echo "unit tests: PASS"
