#!/usr/bin/env bash
# oauth2-proxy config check: (1) start the EXACT pinned image from docker-compose.yml with oauth2-proxy/oauth2-proxy.cfg,
# dummy secrets and a throwaway valkey; it validates the whole config at start (unknown/typo'd keys, bad URLs, bad cookie
# secret all abort with "invalid configuration"), then /ping must answer and an anonymous /oauth2/auth must return 401.
# (2) a control run with a deliberately typo'd copy must FAIL, proving the check can see typos. (3) pytest over the cfg
# (tests/config/test_oauth2_proxy_config.py).
# Off-the-shelf: oauth2-proxy itself (no standalone lint/dry-run command exists, see docs/design/08-ai-code-risks.md);
# the security-option assertions are a custom test ("no off-the-shelf tool"). Docker-only. Exit 0 clean, 1 findings, 2 tool error.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
IMG=$(grep -m1 -oE 'quay.io/oauth2-proxy/oauth2-proxy:[^[:space:]]+@sha256:[0-9a-f]{64}' docker-compose.yml) || { echo "oauth2-proxy image not pinned by digest" >&2; exit 2; }
VK=$(grep -m1 -oE 'valkey/valkey:[^[:space:]]+@sha256:[0-9a-f]{64}' docker-compose.yml) || { echo "valkey image not pinned by digest" >&2; exit 2; }
CFG="${OAUTH2_PROXY_CFG:-$ROOT/oauth2-proxy/oauth2-proxy.cfg}"
NET="o2lint-$$"; W="$(mktemp -d)"; rc=0
cleanup() { docker rm -f "o2lint-vk-$$" "o2lint-px-$$" "o2lint-ty-$$" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; rm -rf "$W"; }
trap cleanup EXIT
echo "### oauth2-proxy ($IMG)"
docker network create --internal "$NET" >/dev/null
docker run -d --name "o2lint-vk-$$" --network "$NET" --network-alias valkey "$VK" valkey-server --requirepass dummy-pass >/dev/null
COOKIE=$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')
px() { # px <name> <cfg-file>  -> start detached (no published ports, no egress)
  docker run -d --name "$1" --network "$NET" -v "$2:/c.cfg:ro" --entrypoint /bin/oauth2-proxy \
    -e OAUTH2_PROXY_CLIENT_SECRET=dummy-client-secret -e OAUTH2_PROXY_COOKIE_SECRET="$COOKIE" -e OAUTH2_PROXY_REDIS_PASSWORD=dummy-pass \
    -e OAUTH2_PROXY_OIDC_ISSUER_URL=https://corroborate.example/auth/realms/corroborate \
    -e OAUTH2_PROXY_LOGIN_URL=https://corroborate.example/auth/realms/corroborate/protocol/openid-connect/auth \
    -e OAUTH2_PROXY_REDIRECT_URL=https://corroborate.example/oauth2/callback -e OAUTH2_PROXY_WHITELIST_DOMAINS=corroborate.example \
    "$IMG" --config=/c.cfg >/dev/null
}
settle() { # settle <name>: wait up to 20 s for exit or a healthy /ping
  for _ in $(seq 20); do
    [[ "$(docker inspect -f '{{.State.Running}}' "$1")" == true ]] || return 1
    docker exec "$1" wget -q -O /dev/null http://127.0.0.1:4180/ping 2>/dev/null && return 0; sleep 1; done; return 1
}
px "o2lint-px-$$" "$CFG"
if settle "o2lint-px-$$"; then
  echo "start: ok (config accepted, /ping answers)"
  code=$(docker exec "o2lint-px-$$" wget -S -q -O /dev/null http://127.0.0.1:4180/oauth2/auth 2>&1 | grep -oE 'HTTP/1\.[01] [0-9]{3}' | awk '{print $2}' | tail -1) || true
  if [[ "$code" == 401 ]]; then echo "anonymous /oauth2/auth: 401 ok"; else echo "anonymous /oauth2/auth returned '$code', expected 401"; rc=1; fi
else
  echo "start: FAILED"; docker logs "o2lint-px-$$" 2>&1 | grep -v 'redis: ' | tail -15; rc=1
fi
# control: a typo'd key must be rejected, otherwise this check proves nothing
sed 's/^proxy_prefix[[:space:]]*=/proxy_prefixx =/' "$CFG" > "$W/typo.cfg"; chmod 644 "$W/typo.cfg"
px "o2lint-ty-$$" "$W/typo.cfg"
if settle "o2lint-ty-$$"; then echo "control: typo'd config was ACCEPTED, the start check is blind" >&2; rc=2; else echo "control: typo'd key rejected (good)"; fi
docker run --rm -e REPO_ROOT=/repo -e OAUTH2_PROXY_CFG=/cfg/oauth2-proxy.cfg -e PIP_DISABLE_PIP_VERSION_CHECK=1 \
  -v "$ROOT:/repo:ro" -v "$CFG:/cfg/oauth2-proxy.cfg:ro" "$PY_IMG" sh -c \
  'pip install -q --root-user-action=ignore --target /tmp/site -r /repo/tests/config/requirements.txt >/dev/null && cd /tmp && PYTHONPATH=/tmp/site:/repo/tests/config PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q -rfxX /repo/tests/config/test_oauth2_proxy_config.py' \
  || { prc=$?; [[ $prc -eq 1 ]] && { [[ $rc -eq 2 ]] || rc=1; } || exit 2; }
exit $rc
