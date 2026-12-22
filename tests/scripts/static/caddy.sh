#!/usr/bin/env bash
# Caddyfile lint: `caddy fmt --diff`, `caddy validate`, `caddy adapt --pretty` per environment overlay (dev / staging / prod),
# then pytest over the adapted JSON (tests/config/test_caddy_config.py).
# Off-the-shelf: only the Caddy built-ins exist (fmt/validate/adapt). No maintained Caddyfile security linter was found
# (docs/design/08-ai-code-risks.md, "Caddyfile linting"), so the structural assertions are a custom test.
# Image: the EXACT tag@digest pinned in docker-compose.yml (read from it, never duplicated here). pytest runs in the pinned
# python image from lib.sh with tests/config/requirements.txt. Docker-only. Exit 0 clean, 1 findings, 2 tool error.
# CADDYFILE=/path overrides the file under test (used for mutation controls).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
IMG=$(grep -m1 -oE 'caddy:[^[:space:]]+@sha256:[0-9a-f]{64}' docker-compose.yml) || { echo "caddy image not pinned by digest in docker-compose.yml" >&2; exit 2; }
ADAPT="$OUT/caddy"; mkdir -p "$ADAPT"; rm -f "$ADAPT"/caddy-*.json
rc=0
# env -> overlay dir that the compose overlay mounts at /etc/caddy/env, plus dummy values for the env file variables.
declare -A DIR=([dev]=caddy/dev [staging]=caddy/acme [prod]=caddy/acme)
declare -A HSTS=([dev]="max-age=86400" [staging]="max-age=86400" [prod]="max-age=31536000; includeSubDomains")
declare -A PORT=([dev]=8443 [staging]=443 [prod]=443)
declare -A HOST=([dev]=corroborate.test [staging]=staging.corroborate.example [prod]=corroborate.example)
crun() { # crun <env> <caddy args...>  (read-only mounts, no network needed)
  local e=$1; shift
  docker run --rm --network none -e PUBLIC_HOST="${HOST[$e]}" -e PUBLIC_PORT="${PORT[$e]}" \
    -e PUBLIC_HOSTPORT="$([[ ${PORT[$e]} == 443 ]] && echo "${HOST[$e]}" || echo "${HOST[$e]}:${PORT[$e]}")" -e HSTS_VALUE="${HSTS[$e]}" \
    -e ACME_EMAIL=ops@example.org -e ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory \
    -v "${CADDYFILE:-$ROOT/caddy/Caddyfile}:/etc/caddy/Caddyfile:ro" -v "$ROOT/${DIR[$e]}:/etc/caddy/env:ro" "$IMG" caddy "$@"
}
echo "### caddy ($IMG)"
if out=$(crun prod fmt --diff /etc/caddy/Caddyfile 2>&1); then echo "fmt: clean"; else
  echo "fmt: Caddyfile is not normalised (fix: caddy fmt --overwrite caddy/Caddyfile)"; echo "$out" | grep -E '^[-+] ' | head -20; rc=1; fi
for e in dev staging prod; do
  if v=$(crun "$e" validate --config /etc/caddy/Caddyfile --adapter caddyfile 2>&1); then echo "validate[$e]: ok"; else echo "validate[$e]: FAILED"; echo "$v" | tail -5; rc=1; fi
  crun "$e" adapt --config /etc/caddy/Caddyfile --adapter caddyfile --pretty 2>"$ADAPT/adapt-$e.err" > "$ADAPT/caddy-$e.json" \
    || { echo "adapt[$e]: FAILED"; cat "$ADAPT/adapt-$e.err"; exit 2; }
  # adapt warnings other than the fmt one are findings
  w=$(grep -v 'not formatted' "$ADAPT/adapt-$e.err" || true); [[ -z "$w" ]] || { echo "adapt[$e] warnings:"; echo "$w"; rc=1; }
done
# structural tests (python in docker, pinned; plain `pytest tests/config` works too when CADDY_ADAPTED_DIR points here)
docker run --rm --network bridge -e CADDY_ADAPTED_DIR=/adapted -e REPO_ROOT=/repo -e PIP_DISABLE_PIP_VERSION_CHECK=1 \
  -v "$ROOT:/repo:ro" -v "$ADAPT:/adapted:ro" "$PY_IMG" sh -c \
  'pip install -q --root-user-action=ignore --target /tmp/site -r /repo/tests/config/requirements.txt >/dev/null && cd /tmp && PYTHONPATH=/tmp/site:/repo/tests/config PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q -rfxX /repo/tests/config/test_caddy_config.py' \
  || { prc=$?; [[ $prc -eq 1 ]] && rc=1 || exit 2; }
exit $rc
