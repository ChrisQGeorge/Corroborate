#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# Keycloak realm guard, two layers:
#  1. custom pytest assertions over keycloak/realm-corroborate.json (tests/config/test_keycloak_realm.py; no off-the-shelf realm auditor exists).
#  2. import proof: build the SAME image as docker-compose.yml (keycloak/Dockerfile), start it in a throwaway container (start-dev --import-realm, H2, loopback only),
#     then read back the effective realm through the admin API and compare the security-critical settings with the file.
#     The container gets the compose file's --features-disabled list; serverinfo must show none of those enabled.
#     (keycloak-config-cli would only re-prove "imports cleanly"; the real server import + readback proves more, with no extra image.)
# Usage: keycloak.sh [--no-import]   Exit 0 ok, 1 invariant/readback mismatch, 2 tool error.
do_import=1; [[ "${1:-}" == "--no-import" ]] && do_import=0
rc=0
docker run --rm -v "$ROOT:/src:ro" -w /src "$PY_IMG" sh -c 'pip install -q --disable-pip-version-check pytest==8.* >/dev/null 2>&1 && python -I -m pytest -q -p no:cacheprovider tests/config/test_keycloak_realm.py' || rc=1
[[ $do_import == 1 ]] || exit $rc

KC_OFF="$(grep -oE -- '--features-disabled=[a-z0-9,:-]+' docker-compose.yml | head -1 | cut -d= -f2)"
[[ -n "$KC_OFF" ]] || { echo "no --features-disabled list in docker-compose.yml" >&2; exit 2; }
name="kc-realm-check-$$"; tmp="$(mktemp -d)"; KC_IMG="corroborate-keycloak:realm-check-$$"
trap 'docker rm -f "$name" >/dev/null 2>&1 || true; docker image rm "$KC_IMG" >/dev/null 2>&1 || true; rm -rf "$tmp"' EXIT
KC_MAIL="$(grep -oE -- '--spi-events-listener--email--include-events=[a-z_,]+' docker-compose.yml | head -1)"
[[ -n "$KC_MAIL" ]] || { echo "no mail listener event list in docker-compose.yml" >&2; exit 2; }
docker build -q -t "$KC_IMG" keycloak >/dev/null || { echo "keycloak image did not build" >&2; exit 2; }
mkdir -p "$tmp/import"; cp keycloak/realm-corroborate.json "$tmp/import/"; chmod -R a+rX "$tmp"
pass="$(head -c 18 /dev/urandom | base64 | tr -d '/+=')"   # throwaway, container-local
docker run -d --name "$name" -p 127.0.0.1::8080 -v "$tmp/import:/opt/keycloak/data/import:ro" \
  -e KC_BOOTSTRAP_ADMIN_USERNAME=check -e KC_BOOTSTRAP_ADMIN_PASSWORD="$pass" -e KC_HEALTH_ENABLED=true \
  -e KC_SSL_REQUIRED=external -e PUBLIC_HOST=localhost -e PUBLIC_HOSTPORT=localhost:8443 -e OAUTH2_PROXY_CLIENT_SECRET=throwaway-not-a-secret \
  -e KC_SMTP_HOST=localhost -e KC_SMTP_PORT=25 -e KC_SMTP_FROM=a@example.invalid -e KC_SMTP_AUTH=false -e KC_SMTP_USER= -e KC_SMTP_PASSWORD= -e KC_SMTP_SSL=false -e KC_SMTP_STARTTLS=false \
  "$KC_IMG" start-dev --import-realm "--features-disabled=$KC_OFF" "$KC_MAIL" >/dev/null || exit 2
port="$(docker port "$name" 8080/tcp | head -1 | sed 's/.*://')"
for i in $(seq 1 90); do
  curl -fsS "http://127.0.0.1:$port/realms/corroborate/.well-known/openid-configuration" >/dev/null 2>&1 && break
  docker ps -q --filter "name=$name" | grep -q . || { echo "keycloak exited during import:" >&2; docker logs "$name" 2>&1 | tail -30 >&2; exit 2; }
  sleep 3; [[ $i == 90 ]] && { echo "keycloak import timed out" >&2; docker logs "$name" 2>&1 | tail -30 >&2; exit 2; }
done
tok="$(curl -fsS -d client_id=admin-cli -d username=check --data-urlencode "password=$pass" -d grant_type=password "http://127.0.0.1:$port/realms/master/protocol/openid-connect/token" | python3 -I -c 'import json,sys;print(json.load(sys.stdin)["access_token"])')" || exit 2
curl -fsS -H "Authorization: Bearer $tok" "http://127.0.0.1:$port/admin/realms/corroborate" > "$OUT/keycloak-realm-effective.json" || exit 2
curl -fsS -H "Authorization: Bearer $tok" "http://127.0.0.1:$port/admin/realms/corroborate/clients?clientId=corroborate-web" > "$OUT/keycloak-client-effective.json" || exit 2
curl -fsS -H "Authorization: Bearer $tok" "http://127.0.0.1:$port/admin/realms/corroborate/authentication/required-actions" > "$OUT/keycloak-actions-effective.json" || exit 2
curl -fsS -H "Authorization: Bearer $tok" "http://127.0.0.1:$port/admin/realms/corroborate/users/profile" > "$OUT/keycloak-profile-effective.json" || exit 2
for q in flows:authentication/flows browser-flow:authentication/flows/browser-mfa/executions reset-flow:authentication/flows/reset-credentials-mfa/executions grant-flow:authentication/flows/direct-grant-mfa/executions moderator:roles/moderator/composites admin-role:roles/admin/composites default-roles:roles/default-roles-corroborate/composites; do
  curl -fsS -H "Authorization: Bearer $tok" "http://127.0.0.1:$port/admin/realms/corroborate/${q#*:}" > "$OUT/keycloak-${q%%:*}-effective.json" || exit 2
done
curl -fsS -H "Authorization: Bearer $tok" "http://127.0.0.1:$port/admin/serverinfo" > "$OUT/keycloak-serverinfo.json" || exit 2
python3 -I - "$OUT/keycloak-realm-effective.json" "$OUT/keycloak-client-effective.json" "$OUT/keycloak-serverinfo.json" "$KC_OFF" \
  "$OUT/keycloak-actions-effective.json" "$OUT/keycloak-profile-effective.json" "$OUT" <<'PY' || rc=1
import json, re, sys
r = json.load(open(sys.argv[1])); c = json.load(open(sys.argv[2]))[0]
want = {"sslRequired": "external", "bruteForceProtected": True, "verifyEmail": True, "registrationAllowed": True, "revokeRefreshToken": True,
        "eventsEnabled": True, "editUsernameAllowed": False, "accessTokenLifespan": 300, "resetPasswordAllowed": True, "rememberMe": True, "permanentLockout": False,
        "failureFactor": 5, "eventsExpiration": 604800, "actionTokenGeneratedByUserLifespan": 300,
        "ssoSessionIdleTimeoutRememberMe": 2592000, "ssoSessionMaxLifespanRememberMe": 7776000}
bad = [f"realm.{k}: effective {r.get(k)!r}, expected {v!r}" for k, v in want.items() if r.get(k) != v]
bad += [f"client.{k}: effective {c.get(k)!r}, expected {v!r}" for k, v in {"publicClient": False, "implicitFlowEnabled": False, "directAccessGrantsEnabled": False, "serviceAccountsEnabled": False}.items() if c.get(k) != v]
if (c.get("attributes") or {}).get("pkce.code.challenge.method") != "S256": bad.append("client PKCE is not S256 after import")
if "length(12)" not in (r.get("passwordPolicy") or ""): bad.append("effective passwordPolicy lost length(12)")
if c.get("secret") in ("${OAUTH2_PROXY_CLIENT_SECRET}",): bad.append("client secret placeholder was not substituted")
# serverinfo names are upper case with "_" and may carry a version suffix (TOKEN_EXCHANGE_STANDARD_V2)
on = {re.sub(r"_V\d+$", "", f["name"]).lower().replace("_", "-") for f in json.load(open(sys.argv[3]))["features"] if f["enabled"]}
bad += [f"feature {n}: listed in --features-disabled but enabled" for n in sys.argv[4].split(",") if n in on]
if "passwordBlacklist(common-passwords.txt)" not in (r.get("passwordPolicy") or ""): bad.append("effective passwordPolicy lost the password list")
if sorted(r.get("eventsListeners") or []) != ["corroborate-account-events", "email", "jboss-logging"]: bad.append(f"event listeners: {r.get('eventsListeners')}")
actions = {a["alias"]: a for a in json.load(open(sys.argv[5]))}
for alias in ("CONFIGURE_TOTP", "UPDATE_PASSWORD", "UPDATE_EMAIL", "webauthn-register", "webauthn-register-passwordless", "delete_credential"):
    age = (actions.get(alias, {}).get("config") or {}).get("max_auth_age")
    if not actions.get(alias, {}).get("enabled") or age != "300": bad.append(f"required action {alias}: max_auth_age {age!r}")
names = sorted(a["name"] for a in json.load(open(sys.argv[6]))["attributes"])
if names != ["email", "pseudonym", "resetNotBefore", "username"]: bad.append(f"user profile attributes: {names}")
read = lambda n: json.load(open(f"{sys.argv[7]}/keycloak-{n}-effective.json"))
for k, v in {"browserFlow": "browser-mfa", "resetCredentialsFlow": "reset-credentials-mfa", "directGrantFlow": "direct-grant-mfa"}.items():
    if r.get(k) != v: bad.append(f"realm.{k}: effective {r.get(k)!r}, expected {v!r}")
lost = {"browser", "direct grant", "registration", "reset credentials", "clients", "first broker login", "docker auth"} - {f["alias"] for f in read("flows")}
if lost: bad.append(f"built-in flows missing after import: {sorted(lost)}")
for name in ("browser", "reset", "grant"):
    steps = read(f"{name}-flow")
    at = next((i for i, e in enumerate(steps) if str(e.get("displayName")).endswith("privileged needs passkey")), None)
    inner = [] if at is None else [(e.get("providerId"), e["requirement"]) for e in steps[at + 1:] if e["level"] > steps[at]["level"]]
    if at is None or steps[at]["requirement"] != "CONDITIONAL" or ("deny-access-authenticator", "REQUIRED") not in inner or ("conditional-user-role", "REQUIRED") not in inner:
        bad.append(f"{name} flow: the privileged-account denial is missing after import")
for n in ("moderator", "admin-role"):
    if [x["name"] for x in read(n)] != ["privileged"]: bad.append(f"{n}: composites {[x['name'] for x in read(n)]}")
if {"privileged", "moderator", "admin"} & {x["name"] for x in read("default-roles")}: bad.append("a privileged role is a default role")
print("### keycloak import + readback: " + ("FAIL" if bad else "ok (realm imported into pinned Keycloak, effective settings match)"))
for b in bad: print("- " + b)
sys.exit(1 if bad else 0)
PY
exit $rc
