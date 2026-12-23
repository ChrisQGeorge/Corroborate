#!/usr/bin/env bash
# Network membership guard: renders dev, staging and prod with `docker compose config` (throwaway values, no stack), then
# runs tests/config/test_compose_networks.py over the JSON in the pinned python image. Exit 0 clean, 1 findings, 2 tool error.
#   compose.sh                 render and test
#   compose.sh --render DIR    render only (DIR/compose-<env>.json)
# COMPOSE_EXTRA=/path/override.yml is appended to every environment (mutation controls).
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"

render() { # render <dir>
  local dir=$1 e
  mkdir -p "$dir"; rm -f "$dir"/compose-*.json
  sed -e 's/^PUBLIC_HOST=$/PUBLIC_HOST=x.example.org/;s/^PUBLIC_HOSTPORT=$/PUBLIC_HOSTPORT=x.example.org/' \
      -e 's/^ACME_EMAIL=$/ACME_EMAIL=ops@example.org/;s/^KC_SMTP_HOST=$/KC_SMTP_HOST=smtp.example.org/' \
      -e 's/^KC_SMTP_FROM=$/KC_SMTP_FROM=noreply@example.org/' .env.staging.example > "$dir/env.staging"
  sed -e 's/^PUBLIC_HOST=$/PUBLIC_HOST=x.example.org/;s/^PUBLIC_HOSTPORT=$/PUBLIC_HOSTPORT=x.example.org/' \
      -e 's/^ACME_EMAIL=$/ACME_EMAIL=ops@example.org/;s/^KC_SMTP_HOST=$/KC_SMTP_HOST=smtp.example.org/' \
      -e 's/^KC_SMTP_FROM=$/KC_SMTP_FROM=noreply@example.org/' .env.prod.example > "$dir/env.prod"
  sed -i 's/^ALERT_EMAIL_TO=$/ALERT_EMAIL_TO=ops@example.org/' "$dir/env.staging" "$dir/env.prod"
  cp .env.example "$dir/env.dev"
  for e in dev staging prod; do
    local files=(-f docker-compose.yml -f "docker-compose.$e.yml")
    [[ -z "${COMPOSE_EXTRA:-}" ]] || files+=(-f "$COMPOSE_EXTRA")
    # env -i: a shell variable would outrank --env-file
    env -i PATH="$PATH" HOME="$HOME" docker compose --env-file "$dir/env.$e" "${files[@]}" config --format json \
      > "$dir/compose-$e.json" || { echo "compose config failed for $e" >&2; return 2; }
  done
}

if [[ "${1:-}" == "--render" ]]; then render "${2:?usage: compose.sh --render DIR}"; exit 0; fi
render "$OUT/compose" || exit 2
rc=0
docker run --rm --network bridge -e COMPOSE_RENDERED_DIR=/rendered -e REPO_ROOT=/repo -e PIP_DISABLE_PIP_VERSION_CHECK=1 \
  -v "$ROOT:/repo:ro" -v "$OUT/compose:/rendered:ro" "$PY_IMG" sh -c \
  'pip install -q --root-user-action=ignore --target /tmp/site -r /repo/tests/config/requirements.txt >/dev/null && cd /tmp && PYTHONPATH=/tmp/site PYTHONDONTWRITEBYTECODE=1 python -m pytest --noconftest -p no:cacheprovider -q /repo/tests/config/test_compose_networks.py /repo/tests/config/test_alerting_config.py' \
  || { prc=$?; [[ $prc -eq 1 ]] && rc=1 || exit 2; }
exit $rc
