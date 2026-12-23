#!/usr/bin/env bash
# Replaces the generated secrets of a running DEVELOPMENT stack. Procedure: docs/runbooks/secret-rotation.md.
#   scripts/rotate-secrets.sh            rotate
#   ENV_FILE=<file> selects the environment (default ./.env); it must hold COMPOSE_FILE, or COMPOSE_FILE is set in the shell.
# Rotates the database, Valkey, proxy client, proxy cookie, master seed client, bootstrap admin and test user secrets,
# ends every session and restarts keycloak, valkey and oauth2-proxy. The stack is unavailable for a few minutes.
# Secret values are never printed and never passed as process arguments.
# Staging and production are refused: their values live in secrets/<env>/ and follow the manual procedure.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
umask 077
ENV_FILE="${ENV_FILE:-./.env}"; [[ "$ENV_FILE" == */* ]] || ENV_FILE="./$ENV_FILE"
[[ -f "$ENV_FILE" ]] || { echo "FAIL: $ENV_FILE missing" >&2; exit 2; }
getv() { grep -E "^$1=" "$ENV_FILE" | head -1 | cut -d= -f2- || true; }
compose_file="${COMPOSE_FILE:-$(getv COMPOSE_FILE)}"
case "$compose_file" in
  *docker-compose.prod.yml*|*docker-compose.staging.yml*) echo "FAIL: this script is for development stacks only" >&2; exit 2;;
  *docker-compose.dev.yml*) ;;
  *) echo "FAIL: COMPOSE_FILE does not name the development overlay" >&2; exit 2;;
esac
export COMPOSE_FILE="$compose_file"
compose() { docker compose --env-file "$ENV_FILE" "$@" </dev/null; }
compose_in() { docker compose --env-file "$ENV_FILE" "$@"; }   # keeps stdin

running="$(compose ps --status running --services)"
for s in keycloak keycloak-db valkey oauth2-proxy; do
  grep -qx "$s" <<<"$running" || { echo "FAIL: service $s is not running; start the stack first" >&2; exit 2; }
done

# The secret files that compose actually mounts, so that an instance with its own secret directory is handled too.
declare -A FILE
while IFS=$'\t' read -r name path; do FILE[$name]="$path"; done < <(compose config --format json |
  python3 -I -c 'import json,sys
for k, v in json.load(sys.stdin)["secrets"].items(): print(k, v.get("file", ""), sep="\t")')

KEYS=(KC_DB_PASSWORD VALKEY_PASSWORD OAUTH2_PROXY_CLIENT_SECRET OAUTH2_PROXY_COOKIE_SECRET KC_SEED_CLIENT_SECRET
      KC_ADMIN_PASSWORD)
declare -A NEW
rnd() { head -c "$1" /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'; }
for k in "${KEYS[@]}"; do
  f="${FILE[${k,,}]:-}"
  [[ -n "$f" && -f "$f" ]] || { echo "FAIL: no secret file for ${k,,}; run scripts/init-secrets.sh" >&2; exit 2; }
  NEW[$k]="$(rnd 32)"
done
NEW[OAUTH2_PROXY_COOKIE_SECRET]="$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')"   # exactly 32 bytes
NEW[TEST_USER_PASSWORD]="$(rnd 18)"

# The previous values are kept until the run has finished, for recovery after a failure part way.
backup="$ENV_FILE.before-rotation"
[[ ! -e "$backup" ]] || { echo "FAIL: $backup exists: an earlier run did not finish (see the runbook)" >&2; exit 2; }

KC=/opt/keycloak/bin/kcadm.sh
CFG=/tmp/kcadm-rotate.config
TMP_CLIENT="tmp-rotate-$(head -c 4 /dev/urandom | od -An -tx1 | tr -d ' \n')"
TMP_SECRET="$(rnd 32)"; export TMP_SECRET
kc() { compose exec -T keycloak "$KC" "$@" --config "$CFG"; }
kc_in() { compose_in exec -T keycloak "$KC" "$@" --config "$CFG"; }
client_uuid() { kc get clients -r "$1" -q "clientId=$2" --fields id --format csv --noquotes | head -1; }
user_uuid() { kc get users -r "$1" -q "username=$2" -q exact=true --fields id --format csv --noquotes | head -1; }
# JSON on stdin. All generated values are URL-safe, so they need no escaping.
set_password() { printf '{"type":"password","temporary":false,"value":"%s"}' "$3" |
  kc_in update "users/$2/reset-password" -r "$1" -n -f - >/dev/null; }
set_client_secret() { printf '{"secret":"%s"}' "$3" | kc_in update "clients/$2" -r "$1" -m -f - >/dev/null; }

stage="before any change"
finish() {
  rc=$?
  if [[ $rc -ne 0 && -e "$backup" ]]; then
    echo "FAIL: rotation stopped $stage. Previous values: $backup. Recovery: docs/runbooks/secret-rotation.md." >&2
    echo "A temporary admin client $TMP_CLIENT may remain in the master realm; delete it." >&2
  fi
  exit $rc
}
trap finish EXIT
cp "$ENV_FILE" "$backup"

# 1. A temporary admin client. It works whether or not the master realm has been hardened (the password grant is off
#    once it has), and needs no existing credential. Keycloak must be stopped to create it.
stage="while creating the temporary admin client"
compose stop keycloak >/dev/null 2>&1
compose run --rm -T -e TMP_SECRET keycloak bootstrap-admin service \
  --db=postgres --db-username=keycloak --http-relative-path=/auth \
  --db-url=jdbc:postgresql://keycloak-db/keycloak \
  --client-id "$TMP_CLIENT" --client-secret:env TMP_SECRET >/dev/null 2>&1

# 2. The database role. The local socket in the database container needs no password.
stage="while changing the database password"
printf "ALTER ROLE keycloak PASSWORD '%s';\n" "${NEW[KC_DB_PASSWORD]}" |
  compose_in exec -T keycloak-db psql -q -v ON_ERROR_STOP=1 -U keycloak -d keycloak >/dev/null

# 3. The env file and the mounted secret files.
stage="while writing the new values"
for k in "${!NEW[@]}"; do
  # through the environment, so that no value appears in a process list
  K="$k" V="${NEW[$k]}" python3 -I -c 'import os, pathlib, sys
p, k, v = pathlib.Path(sys.argv[1]), os.environ["K"], os.environ["V"]
lines = [line for line in p.read_text().splitlines() if not line.startswith(k + "=")]
p.write_text("\n".join([*lines, f"{k}={v}"]) + "\n")' "$ENV_FILE"
done
for k in "${KEYS[@]}"; do
  f="${FILE[${k,,}]}"
  chmod 600 "$f"; printf '%s' "${NEW[$k]}" > "$f"; chmod 444 "$f"
done

# 4. Restart what reads a secret at start.
stage="while restarting the services"
compose up -d --no-deps --force-recreate --wait --wait-timeout 600 keycloak valkey oauth2-proxy >/dev/null 2>&1

# 5. Values stored inside Keycloak, then every session.
stage="while updating Keycloak"
login() {
  compose exec -T -e TMP_SECRET keycloak sh -c 'KC_CLI_CLIENT_SECRET="$TMP_SECRET" exec '"$KC"' config credentials \
    --config "$1" --server http://localhost:8080/auth --realm master --client "$2"' sh "$CFG" "$TMP_CLIENT" >/dev/null 2>&1
}
for _ in $(seq 30); do login && break; sleep 2; done   # ready can be reported before sign-in answers
login

web="$(client_uuid corroborate corroborate-web)"; [[ -n "$web" ]]
set_client_secret corroborate "$web" "${NEW[OAUTH2_PROXY_CLIENT_SECRET]}"
seed="$(client_uuid master corroborate-seed)"
[[ -z "$seed" ]] || set_client_secret master "$seed" "${NEW[KC_SEED_CLIENT_SECRET]}"
admin_name="$(getv KC_ADMIN)"; admin="$(user_uuid master "${admin_name:-kcadmin}")"
if [[ -n "$admin" ]]; then set_password master "$admin" "${NEW[KC_ADMIN_PASSWORD]}"
else echo "note: bootstrap admin ${admin_name:-kcadmin} does not exist; the new KC_ADMIN_PASSWORD is unused"; fi
test_name="$(getv TEST_USER)"; tester="$(user_uuid corroborate "${test_name:-testuser}")"
[[ -z "$tester" ]] || set_password corroborate "$tester" "${NEW[TEST_USER_PASSWORD]}"

stage="while ending sessions"
kc create logout-all -r corroborate >/dev/null
# shellcheck disable=SC2016  # expanded inside the container
compose exec -T valkey sh -c 'REDISCLI_AUTH="$(cat /run/secrets/valkey_password)" valkey-cli flushall' | grep -qx OK

stage="while deleting the temporary admin client"
tmp="$(client_uuid master "$TMP_CLIENT")"
kc delete "clients/$tmp" -r master >/dev/null
compose exec -T keycloak rm -f "$CFG"

rm -f "$backup"
echo "rotated: ${KEYS[*]} TEST_USER_PASSWORD"
echo "every session has ended. Not rotated here: smtp_password (issued by the mail relay) and Caddy's local CA."
