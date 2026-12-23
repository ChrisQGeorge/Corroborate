"""The admin API and the master realm are absent from the public listener; the operator listener serves them.

The tests in the second half harden the instance's master realm, which disables the password grant that the `kcadm`
fixture and other suites rely on: run this file against its own instance.
"""
import http.client
import json
import os
import socket
import ssl
import subprocess
import time
import urllib.parse

import pytest

from ops_login import Console, totp
from stacklib import ROOT, docker, render

HARDEN = "scripts/harden-master-realm.sh"
# Request targets sent byte for byte: an HTTP library would normalise most of them.
REFUSED = [
    "/auth", "/auth/", "/auth/admin", "/auth/admin/", "/auth/admin/master/console/",
    "/auth/admin/realms/corroborate/users", "/auth/admin/serverinfo", "/auth/realms/master", "/auth/realms/master/",
    "/auth/realms/master/.well-known/openid-configuration", "/auth/realms/master/account/",
    "//auth/admin", "/auth//admin", "/auth/./admin", "/auth/../auth/admin",
    "/auth/realms/corroborate/../master/", "/auth/resources/../admin/", "/auth/resources/../realms/master",
    "/auth/realms/corroborate/%2e%2e/master", "/auth/%2e%2e/auth/admin", "/auth%2fadmin", "/auth/%2fadmin",
    "/auth/%61dmin", "/auth/%252fadmin", "/%61uth/admin", "/auth/realms/%6daster",
    "/AUTH/ADMIN", "/auth/Admin/master/console/", "/auth/Realms/Master", "/auth/realms/MASTER",
    "/auth;x/admin", "/auth;/realms/master", "/auth/admin;x", "/auth/realms;x/master", "/auth/realms/master;x",
    "/auth/realms/corroborate/..;/master", "/auth/resources/..;/admin/",
    "/auth\\admin", "/auth/..\\admin", "/auth/realms\\master", "/auth/realms/corroborate\\..\\master",
    "/auth/realms/corroborate/clients-registrations", "/auth/realms/corroborate/clients-registrations/openid-connect",
    "/auth/metrics", "/auth/health",
]


def raw(stack, method, target, headers=None, body=None, host=None):
    """One HTTPS request to the public listener with the target exactly as written."""
    ctx = ssl.create_default_context(cafile=str(stack.ca))
    sock = ctx.wrap_socket(socket.create_connection((stack.resolve_ip, stack.port), timeout=20),
                           server_hostname=stack.host)
    head = {"Host": host or f"{stack.host}:{stack.port}", "Connection": "close", **(headers or {})}
    if body is not None:
        head["Content-Length"] = str(len(body))
    request = f"{method} {target} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in head.items()) + "\r\n"
    sock.sendall(request.encode() + (body or b""))
    response = http.client.HTTPResponse(sock, method=method)
    response.begin()
    data = response.read()
    sock.close()
    return response.status, data.decode("utf-8", "replace")


@pytest.mark.parametrize("target", REFUSED)
def test_public_listener_refuses(stack, target):
    status, body = raw(stack, "GET", target)
    assert status == 404, (target, status, body[:200])
    assert body in ("", "not found"), body[:200]  # written by the edge, not by Keycloak


def test_public_master_token_endpoint_is_refused(stack):
    status, body = raw(stack, "POST", "/auth/realms/master/protocol/openid-connect/token",
                       {"Content-Type": "application/x-www-form-urlencoded"},
                       b"grant_type=password&client_id=admin-cli&username=x&password=y")
    assert (status, body) == (404, "not found")


def test_public_listener_refuses_other_hosts(stack):
    assert raw(stack, "GET", "/auth/admin", host="localhost")[0] == 421


@pytest.mark.parametrize("target", [
    "/auth/realms/corroborate/.well-known/openid-configuration",
    "/auth/realms/corroborate/account/",
    "/auth/realms/corroborate/protocol/openid-connect/auth?client_id=corroborate-web&response_type=code"
    "&redirect_uri=https%3A%2F%2Fexample.invalid%2F&scope=openid",
])
def test_public_listener_serves_the_application_realm(stack, target):
    status, body = raw(stack, "GET", target)
    assert status in (200, 400) and body != "not found", (status, body[:200])


def test_login_page_and_its_resources_load(stack, edge_client):
    import re
    page = edge_client.get("/oauth2/start?rd=/", follow_redirects=True)
    assert page.status_code == 200 and "kc-form-login" in page.text
    assets = re.findall(r'(?:href|src)="(/auth/resources/[^"]+)"', page.text)
    assert assets
    for asset in assets:
        assert edge_client.get(asset).status_code == 200, asset


def test_operator_listener_is_published_on_loopback_only(stack):
    ports = render(stack)["services"]["caddy"]["ports"]
    ops = [p for p in ports if p["target"] == 8081]
    assert [p["host_ip"] for p in ops] == ["127.0.0.1"]
    address = next((w for w in subprocess.run(["ip", "-4", "route", "get", "192.0.2.1"], capture_output=True,
                                              text=True).stdout.split("src ")[1:]), "").split()
    if not address:
        pytest.skip("the host has no non-loopback address")
    with pytest.raises(OSError):
        socket.create_connection((address[0], int(stack.env["KC_OPS_PORT"])), timeout=3).close()


def test_operator_listener_pins_the_host_name(stack):
    conn = http.client.HTTPConnection("127.0.0.1", int(stack.env["KC_OPS_PORT"]), timeout=20)
    conn.request("GET", "/auth/realms/master", headers={"Host": "attacker.example"})
    assert conn.getresponse().status == 421


@pytest.mark.parametrize("source", ["web", "api", "keycloak", "oauth2-proxy"])
def test_operator_listener_refuses_other_containers(stack, source):
    cid = stack.compose("ps", "-q", source).stdout.strip()
    image = render(stack)["services"]["caddy"]["image"]
    out = docker("run", "--rm", "--network", f"container:{cid}", "--cap-drop", "ALL", "--read-only", "--entrypoint",
                 "sh", image, "-c", "wget -S -O /dev/null --header 'Host: localhost' "
                 "http://caddy:8081/auth/realms/master 2>&1 || true", timeout=60).stdout
    assert "403 Forbidden" in out, out


# ---- hardened master realm ---------------------------------------------------------------------------------------
def harden(stack, *args, **env):
    return subprocess.run([str(ROOT / HARDEN), *args], capture_output=True, text=True, timeout=600,
                          env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
                               "ENV_FILE": str(stack.env_file), **env})


def seed(stack):
    return stack.run_script(str(ROOT / "tests/scripts/seed-test-user.sh"), capture_output=True, text=True, timeout=300)


def kc_exec(stack, script, **kw):
    return stack.exec("keycloak", "bash", "-c", script, **kw)


@pytest.fixture(scope="module")
def admin(stack):
    """Seed before hardening, harden, then enrol the bootstrap admin's second factor over the operator listener."""
    before = seed(stack)
    assert before.returncode == 0, before.stderr
    first = harden(stack)
    assert first.returncode == 0, first.stdout + first.stderr
    console = Console(int(stack.env["KC_OPS_PORT"]))
    page = console.password(stack.env["KC_ADMIN"], stack.env["KC_ADMIN_PASSWORD"])
    offered_code = console.code(page)
    page, secret = console.enrol_totp(page)
    return {"first": first, "code_without_second_factor": offered_code, "console": console,
            "token": console.token(page), "secret": secret}


def api(admin, method, path, body=None):
    c = admin["console"]
    conn = http.client.HTTPConnection("127.0.0.1", c.port, timeout=30)
    conn.request(method, "/auth/admin/realms/" + path, None if body is None else json.dumps(body),
                 {"Host": f"localhost:{c.port}", "Authorization": f"Bearer {token(admin)}",
                  "Content-Type": "application/json"})
    r = conn.getresponse()
    data = r.read()
    return r.status, json.loads(data) if data else None


def token(admin):
    """Master access tokens live 60 s; the session cookie gets a new one without a second login."""
    c = admin["console"]
    return c.token(c.start())


def test_script_is_idempotent_and_prints_no_secret(stack, admin):
    again = harden(stack)
    assert again.returncode == 0 and "already hardened" in again.stdout, again.stdout + again.stderr
    check = harden(stack, "--check")
    assert check.returncode == 0, check.stderr
    output = "".join(p.stdout + p.stderr for p in (admin["first"], again, check))
    for secret_name in ("kc_admin_password", "kc_seed_client_secret"):
        assert (stack.dir / "secrets" / secret_name).read_text() not in output


def test_first_console_login_requires_enrolling_a_second_factor(admin):
    assert admin["code_without_second_factor"] is None
    assert all(u.startswith(admin["console"].origin) for u in admin["console"].visited)


def test_later_logins_need_the_one_time_code(stack, admin):
    console = Console(int(stack.env["KC_OPS_PORT"]))
    page = console.password(stack.env["KC_ADMIN"], stack.env["KC_ADMIN_PASSWORD"])
    assert console.code(page) is None and page.action("kc-otp-login-form")
    time.sleep(30)  # a code is accepted once
    page = console.request("POST", page.action("kc-otp-login-form"),
                           urllib.parse.urlencode({"otp": totp(admin["secret"])}),
                           {"Content-Type": "application/x-www-form-urlencoded"})
    assert console.code(page)


def test_settings_are_in_force(admin):
    status, realm = api(admin, "GET", "master")
    assert status == 200
    assert (realm["bruteForceProtected"], realm["permanentLockout"], realm["failureFactor"]) == (True, False, 5)
    assert (realm["waitIncrementSeconds"], realm["maxFailureWaitSeconds"]) == (60, 900)
    assert (realm["eventsEnabled"], realm["eventsExpiration"]) == (True, 604800)
    assert realm["adminEventsEnabled"] and realm["adminEventsDetailsEnabled"]


def test_password_grant_is_refused(stack, admin):
    p = kc_exec(stack, 'KC_CLI_PASSWORD="$(cat /run/secrets/kc_admin_password)" /opt/keycloak/bin/kcadm.sh config '
                'credentials --config /tmp/t --server http://localhost:8080/auth --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME"',
                check=False)
    assert p.returncode != 0 and "not allowed for direct access" in p.stdout + p.stderr


def test_five_wrong_passwords_lock_the_account(admin):
    status, created = api(admin, "POST", "master/users", {"username": "lockme", "enabled": True})
    assert status == 201
    _, users = api(admin, "GET", "master/users?username=lockme&exact=true")
    uid = users[0]["id"]
    for _ in range(5):
        console = Console(admin["console"].port)
        console.password("lockme", "wrong-password")
        time.sleep(1.5)  # quicker repeats trip the separate quick-login rule
    _, state = api(admin, "GET", f"master/attack-detection/brute-force/users/{uid}")
    assert state["disabled"] is True, state


def test_seed_script_works_after_hardening(stack, admin):
    p = seed(stack)
    assert p.returncode == 0, p.stdout + p.stderr


def test_drift_is_detected(stack, admin):
    assert api(admin, "PUT", "master", {"bruteForceProtected": False})[0] == 204
    try:
        p = harden(stack, "--check")
        assert p.returncode == 1 and "bruteForceProtected" in p.stderr, p.stdout + p.stderr
        rerun = harden(stack)
        assert rerun.returncode == 1 and "bootstrap-admin service" in rerun.stderr, rerun.stdout + rerun.stderr
    finally:
        assert api(admin, "PUT", "master", {"bruteForceProtected": True})[0] == 204


def test_recovery_procedure_and_retired_bootstrap_admin(stack, admin):
    """Runs last: deletes the bootstrap admin, introduces drift and repairs it as the printed procedure says."""
    _, users = api(admin, "GET", f"master/users?username={stack.env['KC_ADMIN']}&exact=true")
    assert api(admin, "PUT", "master", {"bruteForceProtected": False})[0] == 204
    assert api(admin, "DELETE", f"master/users/{users[0]['id']}")[0] == 204
    assert seed(stack).returncode == 0
    secret = "recovery-" + os.urandom(16).hex()
    stack.compose("stop", "keycloak")
    database = ["--db=postgres", "--db-username=keycloak", "--http-relative-path=/auth",
                "--db-url=jdbc:postgresql://keycloak-db/keycloak"]
    stack.compose("run", "--rm", "-e", f"TMP_SECRET={secret}", "keycloak", "bootstrap-admin", "service", *database,
                  "--client-id", "tmp-recovery", "--client-secret:env", "TMP_SECRET")
    stack.compose("up", "-d", "--wait", "keycloak")
    p = harden(stack, "--delete-ops-client", KC_OPS_CLIENT_ID="tmp-recovery", KC_OPS_CLIENT_SECRET=secret)
    assert p.returncode == 0 and "temporary client deleted" in p.stdout, p.stdout + p.stderr
    after = harden(stack)
    assert after.returncode == 0 and "already hardened" in after.stdout, after.stdout + after.stderr
