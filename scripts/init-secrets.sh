#!/usr/bin/env bash
# Idempotent. Never overwrites a real value; secrets are never printed.
#   scripts/init-secrets.sh                 DEV: create .env from .env.example, filling only missing/placeholder secrets,
#                                           then mirror them into secrets/dev/ (mounted by docker-compose.dev.yml)
#   scripts/init-secrets.sh --files <env>   STAGING/PROD (env = staging|prod): write secrets/<env>/<name> files
#                                           (what docker-compose.<env>.yml mounts). No TEST_USER_PASSWORD, ever.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
rnd() { head -c "$1" /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'; }
hex32() { head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'; }   # 32 hex chars = 32 raw ASCII bytes, no decoding ambiguity

if [ "${1:-}" = "--files" ]; then
  env="${2:-}"
  case "$env" in staging|prod) ;; *) echo "usage: $0 [--files staging|prod]" >&2; exit 2;; esac
  d="secrets/$env"; mkdir -p "$d"; chmod 700 "$d"
  # 0444 inside a 0700 dir: the containers run as several non-root uids and a bind mount keeps the host mode.
  put() { # name value
    if [ -s "$d/$1" ]; then return; fi
    printf '%s' "$2" > "$d/$1"; chmod 444 "$d/$1"; echo "wrote $d/$1"
  }
  put kc_admin_password "$(rnd 24)"
  put kc_seed_client_secret "$(rnd 32)"
  put kc_db_password "$(rnd 24)"
  put valkey_password "$(rnd 24)"
  put oauth2_proxy_client_secret "$(rnd 32)"
  put oauth2_proxy_cookie_secret "$(hex32)"
  [ -e "$d/smtp_password" ] || { : > "$d/smtp_password"; chmod 444 "$d/smtp_password"; echo "created EMPTY $d/smtp_password (fill in the relay password if it needs auth)"; }
  echo "$d ready; secrets are not printed."
  exit 0
fi

[ -f .env ] || cp .env.example .env
chmod 600 .env
setv() { # key generator-output
  local cur
  cur="$(grep -E "^$1=" .env | head -1 | cut -d= -f2- || true)"
  if [ -z "$cur" ] || [ "$cur" = "CHANGE_ME" ]; then
    if grep -qE "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
    echo "generated $1"
  fi
}
setv KC_ADMIN_PASSWORD "$(rnd 24)"
setv KC_DB_PASSWORD "$(rnd 24)"
setv KC_SEED_CLIENT_SECRET "$(rnd 32)"
setv VALKEY_PASSWORD "$(rnd 24)"
setv OAUTH2_PROXY_CLIENT_SECRET "$(rnd 32)"
# oauth2-proxy needs a cookie secret of exactly 16/24/32 bytes: 32 lowercase hex chars = 32 raw ASCII bytes (128 bits of entropy), no decoding ambiguity.
setv OAUTH2_PROXY_COOKIE_SECRET "$(hex32)"
setv TEST_USER_PASSWORD "$(rnd 18)"
# dev default: base + dev overlay (.env files from before the compose split lack it)
grep -qE '^COMPOSE_FILE=' .env || { echo 'COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml' >> .env; echo "added COMPOSE_FILE"; }
for kv in PUBLIC_HOSTPORT=corroborate.test:8443 HSTS_VALUE=max-age=86400; do
  grep -qE "^${kv%%=*}=" .env || { echo "$kv" >> .env; echo "added ${kv%%=*}"; }
done
# mirror into secrets/dev/ (what docker-compose.dev.yml mounts); .env stays the source of truth, so this always syncs
mkdir -p secrets/dev; chmod 700 secrets/dev
for k in KC_ADMIN_PASSWORD KC_SEED_CLIENT_SECRET KC_DB_PASSWORD VALKEY_PASSWORD OAUTH2_PROXY_CLIENT_SECRET OAUTH2_PROXY_COOKIE_SECRET; do
  f="secrets/dev/$(echo "$k" | tr 'A-Z' 'a-z')"
  [ ! -e "$f" ] || chmod 600 "$f"
  grep -E "^$k=" .env | head -1 | cut -d= -f2- | tr -d '\n' > "$f"; chmod 444 "$f"
done
echo ".env ready (mode $(stat -c %a .env)); secrets are not printed."
