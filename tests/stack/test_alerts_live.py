"""Login-failure and privileged-access alerts, end to end: real actions, mail read from Mailpit.

The file needs an instance of its own and runs in order: the first test requires an empty event store, and the failed
logins of one test count towards the thresholds of the next (all come from one address). Run with the relaxed rate
limits:

    tests/stack/stack.sh run --file tests/stack/relaxed-limits.yml -- \
        tests/stack/run-live.sh tests/stack/test_alerts_live.py
"""
import json
import os
import re
import time
from urllib.parse import urlencode

import pytest

import flows
from stacklib import StackError, docker

ALERTS = ("LoginFailuresAccount", "LoginFailuresIP", "LoginFailuresGlobal", "LoginLockout", "PrivilegedGrant",
          "AuditConfigChanged")
FORGED_IP = "203.0.113.9"
# Values that must never appear in an alert: every password used, and a password typed into the username box.
WRONG = "Wrong-Password-Marker-4471"
TYPED_AS_NAME = "Typed-As-Username-Marker-8862"
SECRETS = [WRONG, TYPED_AS_NAME]


@pytest.fixture(scope="module")
def accounts(kcadm):
    for attempt in range(12):   # a just-started server on a loaded host can answer 503 to the first sign-ins
        try:
            kcadm.login()
            break
        except StackError:
            if attempt == 11:
                raise
            time.sleep(5)
    made = flows.Accounts(kcadm)
    yield made
    made.cleanup()


def new_account(accounts, prefix):
    user = accounts.create(prefix)
    SECRETS.append(user["password"])
    return user


def query(stack, logsql):
    """Records from the log store, asked from inside its network."""
    out = stack.exec("vmalert", "wget", "-q", "-O-", "--post-data=" + urlencode({"query": logsql, "limit": 1000}),
                     "http://victorialogs:9428/select/logsql/query").stdout
    return [json.loads(line) for line in out.splitlines() if line]


def events(stack, event_type, user_id=None):
    found = [r["_msg"] for r in query(stack, f'_time:1h msg_id:="org.keycloak.events" "{event_type}"')]
    found = [m for m in found if f' type="{event_type}", ' in m]
    return [m for m in found if user_id is None or f'userId="{user_id}"' in m]


def wait_until(probe, timeout, what):
    deadline = time.monotonic() + timeout
    while True:
        found = probe()
        if found:
            return found
        assert time.monotonic() < deadline, f"no {what} within {timeout}s"
        time.sleep(3)


def alerts(mailpit, name):
    """One dict per alert in every mail with this alert name."""
    found = []
    for summary in mailpit.messages():
        if summary.get("Subject") != f"[Corroborate] {name}":
            continue
        text = mailpit.message(summary["ID"])["Text"].replace("\r", "")
        for block in re.split(r"(?m)^(?=alert: )", text)[1:]:
            found.append(dict(re.findall(r"(?m)^(alert|count|window|realm|userId|ipAddress|resourcePath): ?(.*)$", block)))
    return found


def wait_alert(mailpit, name, **want):
    timeout = float(os.environ.get("ALERT_WAIT_SECONDS", 180))
    return wait_until(lambda: [a for a in alerts(mailpit, name) if all(a[k] == v for k, v in want.items())],
                      timeout, f"{name} mail with {want}")[0]


def container_addresses(stack, service):
    cid = stack.compose("ps", "-q", service).stdout.strip()
    networks = json.loads(docker("inspect", cid).stdout)[0]["NetworkSettings"]["Networks"]
    return {n["IPAddress"] for n in networks.values()}


def fail_login(factory, name, password=WRONG):
    flows.app_login(factory(), name, password)


def test_one_typo_and_normal_use_do_not_alert(stack, mailpit, accounts, edge_client_factory):
    users = [new_account(accounts, "calm") for _ in range(3)]
    fail_login(edge_client_factory, users[0]["name"])
    for user in users:
        client = flows.signed_in(edge_client_factory(), user["name"], user["password"])
        client.get("/oauth2/sign_out?rd=/")
    # The pipeline is receiving, so silence below means the rules stayed quiet.
    failed = wait_until(lambda: events(stack, "LOGIN_ERROR", users[0]["id"]), 60, "failed login in the log store")
    succeeded = wait_until(lambda: events(stack, "LOGIN", users[0]["id"]), 60, "login in the log store")
    for record in (failed[0], succeeded[0]):
        address = re.search(r'ipAddress="([^"]+)"', record).group(1)
        assert address not in container_addresses(stack, "caddy"), "the edge's address, not the client's"
    time.sleep(90)  # two evaluations, the evaluation delay and the mail grouping wait
    # MasterRealmLogin is expected: the harness signs in to `master` to create the accounts.
    assert [a for name in ALERTS for a in alerts(mailpit, name)] == []


def test_account_spike_alerts(mailpit, accounts, edge_client_factory):
    user = new_account(accounts, "spike")
    for _ in range(5):
        fail_login(edge_client_factory, user["name"])
        time.sleep(1.5)
    found = wait_alert(mailpit, "LoginFailuresAccount", userId=user["id"])
    assert found["realm"] == "corroborate" and int(found["count"]) >= 5


def test_lockout_alerts(stack, mailpit, accounts, edge_client_factory):
    user = new_account(accounts, "lock")
    for _ in range(5):
        fail_login(edge_client_factory, user["name"])
        if events(stack, "USER_DISABLED_BY_TEMPORARY_LOCKOUT", user["id"]):
            break
    found = wait_alert(mailpit, "LoginLockout", userId=user["id"])
    assert found["realm"] == "corroborate" and found["ipAddress"]


def test_ip_spike_alerts_and_a_typed_field_is_not_read_as_an_address(stack, mailpit, edge_client_factory):
    # Unknown accounts from one source. Each name imitates the fields of a log line.
    for i in range(20):
        fail_login(edge_client_factory, f'x{i}", ipAddress="{FORGED_IP}", userId="forged-{i}')
    fail_login(edge_client_factory, TYPED_AS_NAME)
    found = wait_alert(mailpit, "LoginFailuresIP")
    assert int(found["count"]) >= 20
    assert found["ipAddress"] not in container_addresses(stack, "caddy") | {FORGED_IP}
    every = [a for name in (*ALERTS, "MasterRealmLogin") for a in alerts(mailpit, name)]
    assert not [a for a in every if FORGED_IP in a.values() or a["userId"].startswith("forged")]


def test_global_spike_alerts(mailpit, edge_client_factory):
    assert alerts(mailpit, "LoginFailuresGlobal") == [], "fired before the threshold was reached"
    for i in range(30):
        fail_login(edge_client_factory, f"nobody{i}")
    found = wait_alert(mailpit, "LoginFailuresGlobal")
    assert int(found["count"]) >= 50


def test_role_grant_alerts(mailpit, kcadm, accounts):
    user = new_account(accounts, "grant")
    kcadm.run("add-roles", "-r", "corroborate", "--uid", user["id"], "--rolename", "moderator")
    found = wait_alert(mailpit, "PrivilegedGrant", resourcePath=f"users/{user['id']}/role-mappings/realm")
    assert found["userId"] not in ("", user["id"]), "the administrator who granted"


def test_role_grant_in_master_alerts(mailpit, kcadm):
    # scripts/harden-master-realm.sh turns admin events on for `master`; its test reads that setting back.
    kcadm.run("update", "realms/master", "-s", "adminEventsEnabled=true")
    name = flows.new_name("op")
    kcadm.run("create", "users", "-r", "master", "-s", f"username={name}", "-s", "enabled=true")
    uid = kcadm.json("get", "users", "-r", "master", "-q", f"username={name}")[0]["id"]
    try:
        kcadm.run("add-roles", "-r", "master", "--uid", uid, "--rolename", "admin")
        wait_alert(mailpit, "PrivilegedGrant", resourcePath=f"users/{uid}/role-mappings/realm")
    finally:
        kcadm.run("delete", f"users/{uid}", "-r", "master")


def test_master_login_alerts(stack, mailpit, kcadm):
    name, password = flows.new_name("op"), flows.new_password()
    SECRETS.append(password)
    kcadm.run("create", "users", "-r", "master", "-s", f"username={name}", "-s", "enabled=true",
              "-s", f"email={flows.email_of(name)}", "-s", "firstName=Test", "-s", "lastName=Operator")
    uid = kcadm.json("get", "users", "-r", "master", "-q", f"username={name}")[0]["id"]
    kcadm.run("set-password", "-r", "master", "--userid", uid, "--new-password", password)
    try:
        stack.exec("keycloak", "sh", "-c", 'KC_CLI_PASSWORD="$(cat)" /opt/keycloak/bin/kcadm.sh config credentials '
                   '--config /tmp/kcadm-alert.config --server http://localhost:8080/auth --realm master --user "$1"',
                   "sh", name, input=password)
        found = wait_alert(mailpit, "MasterRealmLogin", userId=uid)
        assert found["realm"] == "master" and found["ipAddress"]
    finally:
        stack.exec("keycloak", "rm", "-f", "/tmp/kcadm-alert.config", check=False)
        kcadm.run("delete", f"users/{uid}", "-r", "master")


def test_audit_config_change_alerts(mailpit, kcadm):
    # Removing the listener is the change that would silence the pipeline; the server still logs that change.
    before = kcadm.json("get", "events/config", "-r", "corroborate")["eventsListeners"]
    try:
        kcadm.run("update", "events/config", "-r", "corroborate", "-s", "eventsListeners=[]")
        found = wait_alert(mailpit, "AuditConfigChanged", resourcePath="events/config")
        assert found["userId"]
    finally:
        kcadm.run("update", "events/config", "-r", "corroborate", "-s", f"eventsListeners={json.dumps(before)}")


def test_alert_mail_carries_no_secret(stack, mailpit):
    mails = [mailpit.message(m["ID"]) for m in mailpit.messages()]
    mails = [m for m in mails if m["Subject"].startswith("[Corroborate] ")]
    assert len(mails) >= 6, "too few alerts for this to mean anything"
    raw = [mailpit.request("GET", f"/api/v1/message/{m['ID']}/raw") for m in mails]
    text = "\n".join([*(str(r) for r in raw), *(m["Text"] + m.get("HTML", "") for m in mails)])
    secrets = SECRETS + [p.read_text() for p in (stack.dir / "secrets").iterdir() if p.is_file() and p.stat().st_size]
    sessions = set()
    for record in query(stack, '_time:1h msg_id:="org.keycloak.events"'):
        sessions.update(re.findall(r'(?:sessionId|code_id)="([^"]{12,})"', record["_msg"]))
    assert sessions, "no session ids collected"
    leaked = [i for i, value in enumerate([*secrets, *sorted(sessions)]) if value in text]
    assert leaked == [], "positions of leaked values"
    assert "eyJ" not in text and "username" not in text
    assert not [name for name in re.findall(r"\b(?:calm|spike|lock|grant|nobody)[0-9a-f]+\b", text)]


def test_sign_in_works_while_the_log_store_is_down(stack, accounts, edge_client_factory):
    user = new_account(accounts, "down")
    stack.compose("stop", "victorialogs")
    try:
        stack.compose("restart", "keycloak")
        stack.compose("up", "-d", "--no-deps", "--wait", "keycloak")
        # The container healthcheck can report ready while the server still answers 503 "Bootstrap in progress".
        probe = edge_client_factory()
        wait_until(lambda: probe.get("/auth/realms/corroborate/.well-known/openid-configuration").status_code == 200,
                   120, "answer from the restarted server")
        slowest = 0.0
        for _ in range(20):
            start = time.monotonic()
            flows.signed_in(edge_client_factory(), user["name"], user["password"])
            slowest = max(slowest, time.monotonic() - start)
        print(f"slowest of 20 sign-ins with the log store stopped: {slowest:.2f}s")
        assert slowest < 15
    finally:
        stack.compose("start", "victorialogs")
