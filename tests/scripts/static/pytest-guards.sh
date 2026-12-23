#!/usr/bin/env bash
# The api pytest guard suite: tests/api/test_ai_guards.py inside the api `test` image (route auth walk, CORS,
# TrustedHost, debug/docs, error leak, header trust, secret defaults: AIR-02..),
# tests/config/ is NOT run here: its caddy tests need the adapted JSON, so caddy.sh / oauth2-proxy.sh / keycloak.sh each run their own slice.
# Docker-only. Exit 0 pass, 1 test failure, 2 tool error (build/pull failed, pytest could not run, no tests collected).
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
rc=0
docker build -q --target test --build-context tests=tests -t corroborate-api-test api >/dev/null || { echo "api test image build failed" >&2; exit 2; }
docker run --rm corroborate-api-test python -m pytest -q -c tests/api/pytest.ini -o addopts="" tests/api/test_ai_guards.py
r=$?; [[ $r -eq 1 ]] && rc=1; [[ $r -gt 1 ]] && exit 2
exit $rc
