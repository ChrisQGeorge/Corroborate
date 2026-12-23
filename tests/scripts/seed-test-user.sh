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
"${COMPOSE[@]}" exec -T -e P="$KC_ADMIN_PASSWORD" keycloak sh -c \
  "$KC config credentials --config $CFG --server http://localhost:8080/auth --realm master --user '${KC_ADMIN:-kcadmin}' --password \"\$P\"" >/dev/null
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
"${COMPOSE[@]}" exec -T -e PW="$TEST_USER_PASSWORD" keycloak sh -c \
  "$KC set-password -r $REALM --userid '$uid' --new-password \"\$PW\" --config $CFG"
"${COMPOSE[@]}" exec -T keycloak rm -f "$CFG"
echo "test user ready: $TEST_USER / <TEST_USER_PASSWORD in $ENV_FILE> (email verified, no required actions)"
