"""Account identity on a live instance: /api/me `id` is the Keycloak user id (`sub`); username and email are labels."""
import json
import os
import secrets
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


@pytest.fixture(scope="module")
def smoke(stack):
    """The smoke test's browser-like client, pointed at this instance (it reads its target at import)."""
    os.environ.update(EDGE_HOST=stack.host, EDGE_PORT=str(stack.port), EDGE_RESOLVE_IP=stack.resolve_ip,
                      EDGE_CA=str(stack.ca))
    sys.modules.pop("smoke_login", None)
    import smoke_login
    return smoke_login


@pytest.fixture
def accounts(kcadm):
    """create(name) -> (user id, password); every account created is removed afterwards."""
    made = []

    def create(name):
        password = "Id-" + secrets.token_hex(16) + "Zz9"
        kcadm.run("create", "users", "-r", "corroborate", "-s", f"username={name}", "-s",
                  f"email={name}@corroborate.test", "-s", "emailVerified=true", "-s", "enabled=true",
                  "-s", "firstName=Id", "-s", "lastName=Test")
        uid = kcadm.json("get", "users", "-r", "corroborate", "-q", f"username={name}", "-q", "exact=true")[0]["id"]
        made.append(uid)
        kcadm.run("update", f"users/{uid}/reset-password", "-r", "corroborate", "-n", "-f", "-",
                  input=json.dumps({"type": "password", "temporary": False, "value": password}))
        return uid, password

    yield create
    for uid in made:
        kcadm.run("delete", f"users/{uid}", "-r", "corroborate", check=False)


def sign_in(smoke, name, password):
    client = smoke.Client()
    _, landed = smoke.login(client, name, password)
    assert landed is not None and landed.status == 200, "login did not complete"
    return client


def me(smoke, client, headers=None):
    r = client.req("GET", f"{smoke.ORIGIN}/api/me", headers=headers)
    assert r.status == 200, (r.status, r.body[:200])
    return json.loads(r.body)


def new_name():
    return "ident" + uuid.uuid4().hex[:8]


def test_id_is_the_keycloak_user_id(smoke, accounts):
    name = new_name()
    uid, password = accounts(name)
    assert me(smoke, sign_in(smoke, name, password)) == {"id": uid, "user": name, "email": f"{name}@corroborate.test"}


def test_another_users_id_in_a_header_changes_nothing(smoke, accounts):
    a, b = new_name(), new_name()
    a_id, a_password = accounts(a)
    b_id, _ = accounts(b)
    client = sign_in(smoke, a, a_password)
    own = me(smoke, client)
    for header in ("X-Auth-Request-User", "X_Auth_Request_User", "X-Auth-Request-Preferred-Username", "X-Forwarded-User"):
        assert me(smoke, client, {header: b_id}) == own, header
    assert own["id"] == a_id
    anonymous = smoke.Client().req("GET", f"{smoke.ORIGIN}/api/me", headers={"X-Auth-Request-User": b_id})
    assert anonymous.status == 401


def test_reregistered_username_is_a_different_account(smoke, accounts, kcadm):
    name = new_name()
    first, password = accounts(name)
    assert me(smoke, sign_in(smoke, name, password))["id"] == first
    kcadm.run("delete", f"users/{first}", "-r", "corroborate")
    second, password = accounts(name)
    after = me(smoke, sign_in(smoke, name, password))
    assert after["user"] == name and after["email"] == f"{name}@corroborate.test"
    assert after["id"] == second != first


def test_email_change_keeps_the_id(smoke, accounts, kcadm):
    name = new_name()
    uid, password = accounts(name)
    assert me(smoke, sign_in(smoke, name, password))["id"] == uid
    changed = f"{name}.new@corroborate.test"
    kcadm.run("update", f"users/{uid}", "-r", "corroborate", "-s", f"email={changed}", "-s", "emailVerified=true")
    after = me(smoke, sign_in(smoke, name, password))
    assert (after["id"], after["email"]) == (uid, changed)


@pytest.fixture
def no_username_claim(kcadm):
    """Removes the `preferred_username` mapper from the realm's `profile` scope, and restores it afterwards."""
    scope = next(s for s in kcadm.json("get", "client-scopes", "-r", "corroborate") if s["name"] == "profile")
    path = f"client-scopes/{scope['id']}/protocol-mappers/models"
    mapper = next(m for m in kcadm.json("get", path, "-r", "corroborate")
                  if m.get("config", {}).get("claim.name") == "preferred_username")
    kcadm.run("delete", f"{path}/{mapper['id']}", "-r", "corroborate")
    yield
    kcadm.run("create", path, "-r", "corroborate", "-f", "-", input=json.dumps(mapper))


def test_client_username_header_does_not_survive_a_missing_claim(smoke, accounts, no_username_claim):
    name = new_name()
    uid, password = accounts(name)
    client = sign_in(smoke, name, password)
    for header in ("X-Auth-Request-Preferred-Username", "X_Auth_Request_Preferred_Username"):
        body = me(smoke, client, {header: "someone-else"})
        assert (body["id"], body["user"]) == (uid, ""), header
