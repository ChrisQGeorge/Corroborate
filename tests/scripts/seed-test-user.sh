#!/usr/bin/env bash
# Creates (or resets the password of) the dev test user in realm `corroborate` via kcadm inside the keycloak container.
# Credentials come from .env (TEST_USER / TEST_USER_PASSWORD); not part of the realm JSON. Idempotent.
# ENV_FILE=<file> reads another env file, for example that of an isolated instance (tests/stack/README.md).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."  # repo root
ENV_FILE="${ENV_FILE:-./.env}"; [[ "$ENV_FILE" == */* ]] || ENV_FILE="./$ENV_FILE"
set -a; . "$ENV_FILE"; set +a
COMPOSE=(docker compose ${COMPOSE_EXTRA:-})
KC=/opt/keycloak/bin/kcadm.sh
REALM=corroborate
CFG=/tmp/kcadm.config      # inside the container, tmpfs-less but throwaway; removed at the end
kc() { "${COMPOSE[@]}" exec -T keycloak "$KC" "$@" --config "$CFG"; }
# The seed client exists once scripts/harden-master-realm.sh has run; a fresh stack has only the bootstrap password.
# Both secrets are read inside the container.
login() { "${COMPOSE[@]}" exec -T keycloak sh -c "$1" sh "$CFG" "${2:-}" >/dev/null 2>&1; }
BASE="exec $KC config credentials --config \"\$1\" --server http://localhost:8080/auth --realm master"
login "KC_CLI_CLIENT_SECRET=\"\$(cat /run/secrets/kc_seed_client_secret)\" $BASE --client corroborate-seed" ||
  login "KC_CLI_PASSWORD=\"\$(cat /run/secrets/kc_admin_password)\" $BASE --user \"\$2\"" "${KC_ADMIN:-kcadmin}" ||
  { echo "FAIL: neither the seed client nor the bootstrap admin can authenticate" >&2; exit 1; }
EMAIL="${TEST_USER}@corroborate.test"
uid="$(kc get users -r "$REALM" -q "username=$TEST_USER" -q exact=true --fields id --format csv --noquotes | head -1 || true)"
if [ -z "$uid" ]; then
  kc create users -r "$REALM" -s "username=$TEST_USER" -s "email=$EMAIL" -s emailVerified=true -s enabled=true \
     -s firstName=Test -s lastName=User -s 'requiredActions=[]' >/dev/null
  uid="$(kc get users -r "$REALM" -q "username=$TEST_USER" -q exact=true --fields id --format csv --noquotes | head -1)"
  echo "created $TEST_USER"
else
  echo "exists $TEST_USER"
fi
# The password goes over stdin, not as a process argument.
pw="${TEST_USER_PASSWORD//\\/\\\\}"; pw="${pw//\"/\\\"}"
printf '{"type":"password","temporary":false,"value":"%s"}' "$pw" |
  kc update "users/$uid/reset-password" -r "$REALM" -n -f -
"${COMPOSE[@]}" exec -T keycloak rm -f "$CFG"
echo "test user ready: $TEST_USER / <TEST_USER_PASSWORD in $ENV_FILE> (email verified, no required actions)"
