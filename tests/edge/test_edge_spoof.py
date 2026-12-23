"""Hits the PUBLIC edge (Caddy); the `client` fixture lives in conftest.py. Marked `edge`; run via `tests/scripts/test.sh --edge`.

Env: EDGE_URL (default https://corroborate.test:8443), EDGE_RESOLVE_IP (default 127.0.0.1, maps the
hostname without /etc/hosts), EDGE_CA (path to exported Caddy root CA; verification is never off),
EDGE_REQUIRED=1 -> an unreachable edge FAILS instead of skipping, EDGE_SESSION_COOKIE ("name=value"
of a valid session, optional) for the real-user check.
"""
import os

import pytest

pytestmark = pytest.mark.edge

SPOOF = {
    "X-Auth-Request-User": "admin-spoof",
    "X-Auth-Request-Email": "admin-spoof@evil.test",
    "X-Forwarded-User": "admin-spoof",
    "X-Forwarded-Email": "admin-spoof@evil.test",
    "X-Forwarded-Uri": "/oauth2/",
    "X-Forwarded-For": "127.0.0.1",
    "X-Real-Ip": "127.0.0.1",
}


# A well-formed account id that is not the caller's, under every identity header name and spelling.
VICTIM = "99999999-9999-4999-8999-999999999999"
ID_SPOOF = {name: VICTIM for name in (
    "X-Auth-Request-User", "x-auth-request-USER", "X_Auth_Request_User", "X-Auth-Request_User",
    "X-Auth-Request-Preferred-Username", "X_Auth_Request_Preferred_Username",
    "X-Forwarded-User", "X-Forwarded-Preferred-Username", "Remote-User",
)}


def _assert_not_spoofed(r):
    assert r.status_code == 401, (r.status_code, r.text[:200])
    assert "spoof" not in r.text.lower()


def test_no_cookie_401(client):
    _assert_not_spoofed(client.get("/api/me"))


def test_spoofed_headers_without_session_401(client):
    _assert_not_spoofed(client.get("/api/me", headers=SPOOF))


@pytest.mark.parametrize("name", sorted(ID_SPOOF))
def test_spoofed_account_id_without_session_401(client, name):
    _assert_not_spoofed(client.get("/api/me", headers={name: VICTIM}))


def test_spoofed_headers_other_paths_not_200(client):
    r = client.get("/api/anything", headers=SPOOF)
    assert r.status_code in (401, 404)
    assert "spoof" not in r.text.lower()


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_state_change_needs_csrf_header_and_origin(client, method):
    assert client.request(method, "/api/anything", headers=SPOOF).status_code == 403
    # header present but wrong Origin: still refused
    h = {**SPOOF, "X-Requested-With": "corroborate-web", "Origin": "https://evil.example"}
    assert client.request(method, "/api/anything", headers=h).status_code == 403


def test_bad_host_rejected(client):
    r = client.get("/api/me", headers={"Host": "evil.example"})
    assert r.status_code in (400, 421)


@pytest.mark.skipif(not os.environ.get("EDGE_SESSION_COOKIE"), reason="no EDGE_SESSION_COOKIE (smoke test covers the logged-in path)")
def test_valid_session_ignores_spoof(client):
    name, _, value = os.environ["EDGE_SESSION_COOKIE"].partition("=")
    r = client.get("/api/me", headers=SPOOF, cookies={name: value})
    assert r.status_code == 200
    assert r.json()["user"] != "admin-spoof"
    assert r.json()["email"] != "admin-spoof@evil.test"


@pytest.mark.skipif(not os.environ.get("EDGE_SESSION_COOKIE"), reason="no EDGE_SESSION_COOKIE (smoke test covers the logged-in path)")
def test_valid_session_keeps_its_own_account_id(client):
    name, _, value = os.environ["EDGE_SESSION_COOKIE"].partition("=")
    own = client.get("/api/me", cookies={name: value}).json()
    r = client.get("/api/me", headers=ID_SPOOF, cookies={name: value})
    assert r.status_code == 200
    assert r.json() == own and own["id"] != VICTIM
