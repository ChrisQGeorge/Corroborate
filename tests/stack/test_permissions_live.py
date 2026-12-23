"""The role x endpoint table (tests/api/access_matrix.py) through the public edge of a live instance.

Accounts are real, and moderator and admin sign in with a passkey. Roles that do not exist in the realm yet are skipped,
never passed. The instance needs relaxed limits:

    tests/stack/stack.sh run --file tests/stack/relaxed-limits.yml -- tests/stack/run-live.sh tests/stack/test_permissions_live.py
"""
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from access_matrix import ACCESS, ROLES
from flows import origin, signed_in
from realm_fixtures import accounts, browser  # noqa: F401
from test_mfa_live import passkey_login, privileged

API_ROWS = [(method, path) for method, path in ACCESS if path.startswith("/api/")]
PASSKEY_ROLES = ("moderator", "admin")
CREATABLE = ("anonymous", "user", *PASSKEY_ROLES)
UNSAFE = ("POST", "PUT", "PATCH", "DELETE")


@pytest.fixture
def session_for(browser, accounts, kcadm):
    """session_for(role) -> (client holding that role's session, account or None)."""
    def make(role: str):
        if role not in CREATABLE:
            pytest.skip(f"the role {role!r} cannot be created yet")
        client = browser()
        if role == "anonymous":
            return client, None
        if role == "user":
            user = accounts.create("perm")
            signed_in(client, user["name"], user["password"])
        else:
            user, passkey = privileged(kcadm, browser, accounts, role, with_passkey=True)
            passkey_login(client, passkey)
        return client, user

    return make


def csrf(client) -> dict:
    return {"X-Requested-With": "test", "Origin": origin(client)}


def filled(path: str) -> str:
    assert "{" not in path, "a path with parameters needs a seeded object here"
    return path


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("method,path", API_ROWS, ids=[f"{m}-{p}" for m, p in API_ROWS])
def test_matrix_at_the_edge(session_for, role, method, path):
    client, user = session_for(role)
    response = client.request(method, filled(path), headers=csrf(client))
    assert response.status_code == ACCESS[(method, path)].expect[role]
    if user and path == "/api/me":
        assert response.json()["id"] == user["id"]


@pytest.mark.parametrize("role", CREATABLE)
def test_spoofed_identity_headers_change_nothing(session_for, accounts, role):
    client, _ = session_for(role)
    other = accounts.create("victim")
    spoof = {"X-Auth-Request-User": other["id"], "X-Auth-Request-Email": other["email"],
             "X-Auth-Request-Preferred-Username": other["name"], "X-Forwarded-User": other["id"]}
    for method, path in API_ROWS:
        plain = client.request(method, filled(path), headers=csrf(client))
        spoofed = client.request(method, filled(path), headers={**csrf(client), **spoof})
        assert (spoofed.status_code, spoofed.content) == (plain.status_code, plain.content), (method, path)


@pytest.mark.parametrize("method", UNSAFE)
def test_unsafe_methods_need_both_csrf_headers(session_for, method):
    client, _ = session_for("user")
    for path in sorted({p for _, p in API_ROWS}):
        good = csrf(client)
        for name, headers in (("none", {}), ("no X-Requested-With", {"Origin": good["Origin"]}),
                              ("no Origin", {"X-Requested-With": "test"}),
                              ("another Origin", {**good, "Origin": f"https://{uuid.uuid4().hex}.test"})):
            assert client.request(method, filled(path), headers=headers).status_code == 403, (path, name)
        # with both, the request passes the gate and reaches the api, which has no such method
        if (method, path) not in ACCESS:
            assert client.request(method, filled(path), headers=good).status_code == 405, path


def test_healthz_is_not_reachable_from_the_edge(browser):
    assert browser().get("/healthz").content != b'{"ok":true}'
