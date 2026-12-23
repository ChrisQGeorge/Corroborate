#!/usr/bin/env bash
# Runs host-side live tests with pytest against one instance.
#   tests/stack/run-live.sh tests/stack/test_stack_live.py          brings up an instance, runs, tears it down
#   STACK_ENV=/path/to/env tests/stack/run-live.sh <pytest args>    reuses a running instance
# Pins come from api/requirements.txt, tests/api/requirements-test.txt and tests/stack/requirements.txt.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."  # repo root
venv="${STACK_VENV:-/tmp/corroborate-stack-venv-$(id -u)}"
pins="$(cat api/requirements.txt tests/api/requirements-test.txt tests/stack/requirements.txt | sha256sum | cut -c1-16)"
if [[ ! -f "$venv/.pins-$pins" ]]; then
  rm -rf "$venv"
  python3 -m venv "$venv"
  # Only the test client and runner are needed on the host, not the api's whole set.
  "$venv/bin/pip" install -q --disable-pip-version-check \
    -r <(grep -v '^-r' tests/api/requirements-test.txt) \
    -r <(grep -E '^(anyio|h11|idna)==' api/requirements.txt) \
    -r tests/stack/requirements.txt
  touch "$venv/.pins-$pins"
fi
cmd=("$venv/bin/python" -m pytest -c tests/api/pytest.ini -o addopts= -p no:cacheprovider "$@")
export STACK_REQUIRED=1
if [[ -n "${STACK_ENV:-}" ]]; then exec "${cmd[@]}"; fi
exec tests/stack/stack.sh run -- "${cmd[@]}"
