#!/usr/bin/env bash
# Upgrade rehearsal: an instance of the previous Keycloak writes a database, the current Keycloak starts on a COPY
# of that volume. Both instances are isolated test stacks (tests/stack/README.md); nothing else is mounted or stopped.
#
#   tests/stack/upgrade-keycloak.sh
#   OLD_REF=<commit>                 the checkout to upgrade from (default: the newest commit with OLD_VERSION)
#   UPGRADE_SKIP_SECRET=kc_db_password    mutation run: the script must then fail
# The migration is one-way. Rolling back means restoring a backup taken before the upgrade.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
OLD_VERSION="${OLD_VERSION:-26.6.4}"
if [[ -z "${OLD_REF:-}" ]]; then
  for c in $(git rev-list HEAD -- docker-compose.yml); do
    if git show "$c:docker-compose.yml" | grep -q "keycloak/keycloak:$OLD_VERSION@"; then OLD_REF="$c"; break; fi
  done
fi
[[ -n "${OLD_REF:-}" ]] || { echo "no commit with Keycloak $OLD_VERSION found; set OLD_REF" >&2; exit 2; }
OLD_IMAGE="$(git show "$OLD_REF:docker-compose.yml" | grep -oE 'quay\.io/keycloak/keycloak:[^ ]+@sha256:[0-9a-f]{64}')"
PG_IMAGE="$(grep -oE 'postgres:[^ ]+@sha256:[0-9a-f]{64}' docker-compose.yml)"
had_old_image=0; docker image inspect "${OLD_IMAGE/:$OLD_VERSION@/@}" >/dev/null 2>&1 && had_old_image=1

work="$(mktemp -d)"; old_env=""; new_env=""
cleanup() {
  local rc=$?
  set +e
  [[ -n "$new_env" ]] && tests/stack/stack.sh down "$new_env"
  [[ -n "$old_env" ]] && "$work/old/tests/stack/stack.sh" down "$old_env"
  git worktree remove --force "$work/old" 2>/dev/null
  [[ $had_old_image == 0 ]] && docker image rm "${OLD_IMAGE/:$OLD_VERSION@/@}" >/dev/null 2>&1
  rm -rf "$work"
  echo "upgrade test: $([[ $rc == 0 ]] && echo PASS || echo "FAIL (exit $rc)")"
  exit $rc
}
trap cleanup EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

# value <env-file> <key>
value() { sed -n "s/^$2=//p" "$1"; }
# dc <env-file> <compose args...>: the env file names the project and its files.
dc() {
  local f="$1"; shift
  [[ "$(value "$f" STACK_NAME)" == cbtest-* ]] || fail "not a test stack: $f"
  ( set -a; . "$f"; set +a; docker compose "$@" )
}
# kc <env-file> <kcadm args...>
kc() {
  local f="$1"; shift
  dc "$f" exec -T keycloak sh -c '
    /opt/keycloak/bin/kcadm.sh config credentials --config /tmp/kcadm.up --server http://localhost:8080/auth \
      --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$(cat /run/secrets/kc_admin_password)" >/dev/null 2>&1 || exit 1
    /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.up; rc=$?; rm -f /tmp/kcadm.up; exit $rc' sh "$@"
}
user_id() { kc "$1" get users -r corroborate -q "username=$2" -q exact=true --fields id --format csv --noquotes; }
# browser <env-file> <python>: run code with the smoke-login helpers against that instance.
browser() {
  ( set -a; . "$1"; set +a; WORK="$work" python3 -I -c "
import os, pickle, sys
sys.path.insert(0, 'tests/scripts')
import smoke_login as s
def who(c):
    r = c.req('GET', s.ORIGIN + '/api/me')
    return r.status
$2" )
}

echo "old: $OLD_REF $OLD_IMAGE"
git worktree add --quiet --detach "$work/old" "$OLD_REF"
old_env="$("$work/old/tests/stack/stack.sh" up --label upg-old)"
(cd "$work/old" && ENV_FILE="$old_env" tests/scripts/seed-test-user.sh >/dev/null && ENV_FILE="$old_env" SMOKE_REGISTER=0 tests/scripts/smoke-login.sh) || fail "old instance: smoke login"
user1="$(value "$old_env" TEST_USER)"; pw="$(value "$old_env" TEST_USER_PASSWORD)"; user2=upgradeuser
kc "$old_env" create users -r corroborate -s "username=$user2" -s "email=$user2@corroborate.test" -s emailVerified=true \
  -s enabled=true -s firstName=Upgrade -s lastName=User >/dev/null
kc "$old_env" set-password -r corroborate --username "$user2" --new-password "$pw"
sub1="$(user_id "$old_env" "$user1")"; sub2="$(user_id "$old_env" "$user2")"
[[ -n "$sub1" && -n "$sub2" ]] || fail "old instance: users not found"
browser "$old_env" "
c = s.Client(); s.login(c, '$user2', 'wrong-' + os.environ['TEST_USER_PASSWORD'])
assert who(c) == 401, 'wrong password was accepted'
c = s.Client(); s.login(c, '$user2', os.environ['TEST_USER_PASSWORD'])
assert who(c) == 200, 'second user cannot log in'
pickle.dump({k: v for k, v in c.jar.items() if k.startswith(('KEYCLOAK_', 'AUTH_SESSION'))}, open(os.environ['WORK'] + '/sso', 'wb'))
"
events_before="$(kc "$old_env" get events -r corroborate -q type=LOGIN_ERROR --fields time,type | grep -c LOGIN_ERROR || true)"
[[ "$events_before" -ge 1 ]] || fail "old instance: the failed login left no event"

# The new instance is created on its own empty database, then stopped. The old one is stopped before the copy.
new_env="$(tests/stack/stack.sh up --label upg-new)"
dc "$new_env" stop >/dev/null 2>&1
dc "$old_env" stop >/dev/null 2>&1
from="$(value "$old_env" STACK_NAME)_keycloak_db"; to="$(value "$new_env" STACK_NAME)_keycloak_db"
docker run --rm --network none -v "$from:/from:ro" -v "$to:/to" "$PG_IMAGE" \
  sh -c 'find /to -mindepth 1 -delete && cp -a /from/. /to/'
# The database holds the old passwords and client secret.
for s in kc_db_password kc_admin_password oauth2_proxy_client_secret; do
  [[ "$s" == "${UPGRADE_SKIP_SECRET:-}" ]] && continue
  target="$(value "$new_env" STACK_DIR)/secrets/$s"
  chmod u+w "$target"; cat "$(value "$old_env" STACK_DIR)/secrets/$s" > "$target"; chmod 444 "$target"
done
# The realm in the database carries the old public address and users, so the new instance takes them over.
for k in PUBLIC_PORT PUBLIC_HOSTPORT EDGE_PORT EDGE_URL TEST_USER_PASSWORD KC_ADMIN_PASSWORD; do
  v="$(value "$old_env" "$k")"
  sed -i "s|^$k=.*|$k=$v|" "$new_env"
done
dc "$new_env" up -d --no-build --wait --wait-timeout 420 > "$work/up.log" 2>&1 || {
  dc "$new_env" logs --no-color --tail=25 keycloak keycloak-db >&2; fail "upgraded instance did not become healthy"; }

dc "$new_env" logs --no-color keycloak > "$work/kc.log"
grep -E 'Updating database|Migrat' "$work/kc.log" || fail "no migration lines in the boot log"
! grep -E ' ERROR ' "$work/kc.log" || fail "errors in the boot log"
version="$(kc "$new_env" get serverinfo --fields 'systemInfo(version)' | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')"
echo "version after upgrade: $version"
[[ "$version" != "$OLD_VERSION" ]] || fail "still on the old version"
[[ "$(user_id "$new_env" "$user1")" == "$sub1" && "$(user_id "$new_env" "$user2")" == "$sub2" ]] || fail "subject ids changed"
echo "subject ids unchanged"
kc "$new_env" get realms/corroborate --fields eventsEnabled,adminEventsEnabled | tr -d ' \n' | grep -q '"eventsEnabled":true' || fail "events are off"
events_after="$(kc "$new_env" get events -r corroborate -q type=LOGIN_ERROR --fields time,type | grep -c LOGIN_ERROR || true)"
[[ "$events_after" -ge "$events_before" ]] || fail "login events were lost"
echo "login-failure events kept: $events_after"
kc "$new_env" get authentication/required-actions -r corroborate --fields alias,priority --format csv --noquotes > "$work/actions"
echo "required action order after upgrade: $(cut -d, -f1 "$work/actions" | tr '\n' ' ')"
awk -F, '$1=="VERIFY_EMAIL"{v=$2} $1=="UPDATE_PASSWORD"{p=$2} END{exit !(v+0 < p+0)}' "$work/actions" \
  || fail "a password would be set before the email address is verified"
dc "$new_env" cp caddy:/data/caddy/pki/authorities/local/root.crt "$(value "$new_env" EDGE_CA)" >/dev/null 2>&1
browser "$new_env" "
c = s.Client(); c.jar.update(pickle.load(open(os.environ['WORK'] + '/sso', 'rb')))
r = c.req('GET', s.ORIGIN + '/oauth2/start?rd=/app', follow=True)
print('single sign-on session from before the upgrade:', 'still valid' if who(c) == 200 else 'login required')
for user in ('$user1', '$user2'):
    c = s.Client(); s.login(c, user, os.environ['TEST_USER_PASSWORD'])
    assert who(c) == 200, user + ' cannot log in with the old password'
    print(user, 'logs in with the old password')
"
ENV_FILE="$new_env" tests/scripts/smoke-login.sh || fail "smoke login on the upgraded instance"
