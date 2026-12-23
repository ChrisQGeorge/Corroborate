"""Implementation of scripts/harden-master-realm.sh (stdlib only). Run that script, not this file."""
import json
import os
import shlex
import subprocess
import sys

KCADM = "/opt/keycloak/bin/kcadm.sh"
SERVER = "http://localhost:8080/auth"
SEED = "corroborate-seed"
FLOW = "browser-admin-2fa"
FORMS = f"{FLOW} forms"
# Keycloak 26.8 admits a token to the admin API only if its client has this scope; it adds it to its own clients alone.
ADMIN_SCOPE = "kc-admin-api"
PASSKEY, OTP = "admin-2fa-webauthn", "admin-2fa-otp"
# client of the `master` realm -> roles of the seed service account
SEED_ROLES = {"corroborate-realm": ["view-users", "query-users", "manage-users"],
              "master-realm": ["view-realm", "view-clients"]}
REALM = {
    "bruteForceProtected": True, "permanentLockout": False, "failureFactor": 5,
    "waitIncrementSeconds": 60, "maxFailureWaitSeconds": 900,
    "eventsEnabled": True, "eventsExpiration": 604800, "adminEventsEnabled": True, "adminEventsDetailsEnabled": True,
    "eventsListeners": ["jboss-logging"],   # the log that the alert rules read
    "browserFlow": FLOW,
}
# The executions under the username/password form, in order: (depth, provider or sub-flow name, requirement).
# A user with a security key is asked for it; every other user is asked for a one-time code and enrols one first.
SECOND_FACTOR = [
    (1, "auth-username-password-form", "REQUIRED"),
    (1, PASSKEY, "CONDITIONAL"),
    (2, "conditional-user-configured", "REQUIRED"),
    (2, "webauthn-authenticator", "REQUIRED"),
    (1, OTP, "CONDITIONAL"),
    (2, "conditional-sub-flow-executed", "REQUIRED"),
    (2, "auth-otp-form", "REQUIRED"),
]
TOP = [(0, "auth-cookie", "ALTERNATIVE"), (0, "auth-spnego", "DISABLED"),
       (0, "identity-provider-redirector", "ALTERNATIVE"), (0, FORMS, "ALTERNATIVE")]
CONDITION = {"flow_to_check": PASSKEY, "check_result": "not-executed"}


class Kc:
    def __init__(self):
        self.config = f"/tmp/kcadm-harden-{os.getpid()}.config"
        env_file = os.environ["HARDEN_ENV_FILE"]
        self.compose = ["docker", "compose", "--env-file", env_file, *shlex.split(os.environ.get("COMPOSE_EXTRA", ""))]

    def exec(self, *cmd, stdin=None, env=()):
        opts = [x for name in env for x in ("-e", name)]  # by name: the value is taken from this process
        return subprocess.run([*self.compose, "exec", "-T", *opts, "keycloak", *cmd],
                              input=stdin if stdin is not None else "", text=True, capture_output=True)

    def login(self, kind):
        base = f'exec {KCADM} config credentials --config "$1" --server {SERVER} --realm master'
        if kind == "ops":
            p = self.exec("sh", "-c", f'KC_CLI_CLIENT_SECRET="$KC_OPS_CLIENT_SECRET" {base} --client "$2"', "sh",
                          self.config, os.environ["KC_OPS_CLIENT_ID"], env=("KC_OPS_CLIENT_SECRET",))
        elif kind == "bootstrap":
            p = self.exec("sh", "-c", f'KC_CLI_PASSWORD="$(cat /run/secrets/kc_admin_password)" {base} --user "$2"',
                          "sh", self.config, os.environ.get("KC_ADMIN", "kcadmin"))
        else:
            p = self.exec("sh", "-c", f'KC_CLI_CLIENT_SECRET="$(cat /run/secrets/kc_seed_client_secret)" {base} '
                          f'--client {SEED}', "sh", self.config)
        return p.returncode == 0

    def run(self, *args, body=None, check=True):
        extra = ["-f", "-"] if body is not None else []
        p = self.exec(KCADM, *args, "-r", "master", *extra, "--config", self.config,
                      stdin=None if body is None else json.dumps(body))
        if check and p.returncode:
            raise RuntimeError(f"kcadm {args[0]} {args[1]} failed: {p.stderr.strip()[-300:]}")
        return p

    def get(self, *args):
        return json.loads(self.run("get", *args).stdout or "null")

    def close(self):
        self.exec("rm", "-f", self.config)


def client(kc, client_id):
    found = kc.get("clients", "-q", f"clientId={client_id}")
    return found[0] if found else None


def shape(executions):
    return [(e["level"], e.get("providerId") or e["displayName"], e["requirement"]) for e in executions]


def frontend_url():
    return f"http://localhost:{os.environ.get('KC_OPS_PORT') or '8180'}/auth"


def flow_drift(kc):
    p = kc.run("get", f"authentication/flows/{FLOW}/executions", check=False)
    if p.returncode:
        return [f"flow {FLOW} is missing"]
    executions = json.loads(p.stdout)
    if shape(executions) != TOP + SECOND_FACTOR:
        return [f"flow {FLOW} differs from the expected second-factor flow"]
    condition = next(e for e in executions if e.get("providerId") == "conditional-sub-flow-executed")
    config = kc.get(f"authentication/config/{condition['authenticationConfig']}") if condition.get(
        "authenticationConfig") else {}
    return [] if config.get("config") == CONDITION else [f"flow {FLOW}: one-time code condition changed"]


def drift(kc):
    found = []
    realm = kc.get("realms/master")
    for key, want in REALM.items():
        if realm.get(key) != want:
            found.append(f"realm {key} is {realm.get(key)!r}, expected {want!r}")
    url = (realm.get("attributes") or {}).get("frontendUrl")
    if url != frontend_url():
        found.append(f"realm frontendUrl is {url!r}, expected {frontend_url()!r}")
    found += flow_drift(kc)
    open_grants = sorted(c["clientId"] for c in kc.get("clients") if c.get("directAccessGrantsEnabled"))
    if open_grants:
        found.append(f"password grant is enabled for: {', '.join(open_grants)}")
    seed = client(kc, SEED)
    if not seed:
        found.append(f"client {SEED} is missing")
    elif (seed.get("publicClient") or seed.get("standardFlowEnabled") or not seed.get("serviceAccountsEnabled")):
        found.append(f"client {SEED} is not a confidential service-account-only client")
    elif ADMIN_SCOPE not in (seed.get("defaultClientScopes") or []):
        found.append(f"client {SEED} lacks the {ADMIN_SCOPE} scope")
    return found


def build_flow(kc):
    if not flow_drift(kc):
        return
    kc.run("update", "realms/master", "-s", "browserFlow=browser")  # a bound flow cannot be deleted
    for f in kc.get("authentication/flows"):
        if f["alias"] == FLOW:
            kc.run("delete", f"authentication/flows/{f['id']}")
    kc.run("create", "authentication/flows/browser/copy", "-s", f"newName={FLOW}")
    forms = f"authentication/flows/{FORMS.replace(' ', '%20')}"
    for e in kc.get(f"authentication/flows/{FLOW}/executions"):
        if e["level"] == 1 and e.get("authenticationFlow"):
            kc.run("delete", f"authentication/executions/{e['id']}")
    for alias, providers in ((PASSKEY, ("conditional-user-configured", "webauthn-authenticator")),
                             (OTP, ("conditional-sub-flow-executed", "auth-otp-form"))):
        kc.run("create", f"{forms}/executions/flow",
               body={"alias": alias, "type": "basic-flow", "provider": "registration-page-form", "description": alias})
        for provider in providers:
            kc.run("create", f"authentication/flows/{alias}/executions/execution", body={"provider": provider})
    wanted = {name: requirement for _, name, requirement in TOP + SECOND_FACTOR}
    for e in kc.get(f"authentication/flows/{FLOW}/executions"):
        name = e.get("providerId") or e["displayName"]
        if e["requirement"] != wanted[name]:
            kc.run("update", f"authentication/flows/{FLOW}/executions", "-n", body={**e, "requirement": wanted[name]})
        if name == "conditional-sub-flow-executed":
            kc.run("create", f"authentication/executions/{e['id']}/config", body={"alias": OTP, "config": CONDITION})


def build_seed_client(kc):
    secret = kc.exec("cat", "/run/secrets/kc_seed_client_secret").stdout
    if not secret:
        raise RuntimeError("secret kc_seed_client_secret is empty: run scripts/init-secrets.sh")
    spec = {"clientId": SEED, "enabled": True, "publicClient": False, "secret": secret,
            "clientAuthenticatorType": "client-secret", "serviceAccountsEnabled": True, "standardFlowEnabled": False,
            "implicitFlowEnabled": False, "directAccessGrantsEnabled": False, "fullScopeAllowed": True}
    current = client(kc, SEED)
    if current:
        kc.run("update", f"clients/{current['id']}", body={**current, **spec})
    else:
        kc.run("create", "clients", body=spec)
    scope = next(s["id"] for s in kc.get("client-scopes") if s["name"] == ADMIN_SCOPE)
    kc.run("update", f"clients/{client(kc, SEED)['id']}/default-client-scopes/{scope}", "-n", body={})
    for owner, roles in SEED_ROLES.items():
        args = [x for role in roles for x in ("--rolename", role)]
        kc.run("add-roles", "--uusername", f"service-account-{SEED}", "--cclientid", owner, *args)


def apply(kc, login_kind):
    settings = [x for k, v in REALM.items() if k != "browserFlow" for x in ("-s", f"{k}={json.dumps(v)}")]
    kc.run("update", "realms/master", *settings, "-s", f"attributes.frontendUrl={frontend_url()}")
    if not kc.login(login_kind):  # the token issuer follows frontendUrl
        raise RuntimeError("login failed after setting frontendUrl")
    build_flow(kc)
    kc.run("update", "realms/master", "-s", f"browserFlow={FLOW}")
    build_seed_client(kc)
    # Last: the password grant would skip the second factor, and this script's bootstrap login uses it.
    for c in kc.get("clients"):
        if c.get("directAccessGrantsEnabled"):
            kc.run("update", f"clients/{c['id']}", "-s", "directAccessGrantsEnabled=false")


RECOVERY = """\
Recovery (all Keycloak nodes must be stopped):
  export COMPOSE_ENV_FILES=<env file>   # and COMPOSE_FILE, if the env file does not set it
  export TMP_SECRET="$(head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=')"
  docker compose stop keycloak
  docker compose run --rm -e TMP_SECRET keycloak bootstrap-admin service \\
    --db=postgres --db-username=keycloak --http-relative-path=/auth \\
    --db-url=jdbc:postgresql://keycloak-db/keycloak \\
    --client-id tmp-recovery --client-secret:env TMP_SECRET
  docker compose up -d --wait keycloak
  KC_OPS_CLIENT_ID=tmp-recovery KC_OPS_CLIENT_SECRET="$TMP_SECRET" scripts/harden-master-realm.sh --delete-ops-client
  unset TMP_SECRET"""


def main(argv):
    if set(argv) - {"--check", "--delete-ops-client"}:
        print("usage: scripts/harden-master-realm.sh [--check | --delete-ops-client]", file=sys.stderr)
        return 2
    check_only = "--check" in argv
    delete_ops = "--delete-ops-client" in argv
    if delete_ops and (check_only or not os.environ.get("KC_OPS_CLIENT_ID")):
        print("--delete-ops-client needs KC_OPS_CLIENT_ID and cannot be combined with --check", file=sys.stderr)
        return 2
    kc = Kc()
    try:
        order = ["ops"] if os.environ.get("KC_OPS_CLIENT_ID") else ["bootstrap", "seed"]
        kind = next((k for k in order if kc.login(k)), None)
        if kind is None:
            print(f"FAIL: cannot authenticate (tried: {', '.join(order)}); is the stack up?\n{RECOVERY}", file=sys.stderr)
            return 1
        if kind != "seed" and not check_only:
            apply(kc, kind)
        try:
            found = drift(kc)
        except RuntimeError as e:
            found = [f"settings cannot be read: {e}"]
        if kind == "seed" and kc.run("get", "users", check=False).returncode == 0:
            found.append(f"client {SEED} can list master users: it holds more than its roles")
        if found:
            print("master realm differs from the hardened settings:", *[f"  - {d}" for d in found],
                  sep="\n", file=sys.stderr)
            if kind == "seed":
                print(RECOVERY, file=sys.stderr)
            return 1
        print("already hardened" if kind == "seed" or check_only else "master realm hardened. Sign in to the admin console now to enrol the second factor")
        if delete_ops:
            current = client(kc, os.environ["KC_OPS_CLIENT_ID"])
            kc.run("delete", f"clients/{current['id']}")
            print("temporary client deleted")
        return 0
    except RuntimeError as e:
        print(f"FAIL: {e}", file=sys.stderr)
        return 1
    finally:
        kc.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
