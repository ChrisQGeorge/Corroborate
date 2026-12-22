"""Identity from the oauth2-proxy hop (api/app/auth.py) and spoofed-header handling at the api.

The api trusts X-Auth-Request-User/-Email because only oauth2-proxy (via Caddy) can reach it. These tests pin
what it reads, what it ignores, and that nothing else (forwarded-*, bearer tokens, cookies) can authenticate.
"""
import pytest
from starlette.requests import Request
from starlette.testclient import TestClient

from app.auth import User, current_user
from app.main import app


@pytest.fixture
def client():
    return TestClient(app, base_url="http://corroborate.test")


def req(headers: dict[str, str]) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw, "method": "GET", "path": "/"})


# ---- current_user (unit) -----------------------------------------------------------------------
def test_current_user_reads_name_and_email():
    assert current_user(req({"X-Auth-Request-User": "alice", "X-Auth-Request-Email": "a@x.test"})) == User("alice", "a@x.test")


def test_current_user_strips_whitespace():
    u = current_user(req({"X-Auth-Request-User": "  alice \t", "X-Auth-Request-Email": " a@x.test "}))
    assert (u.name, u.email) == ("alice", "a@x.test")


def test_current_user_email_optional():
    assert current_user(req({"X-Auth-Request-User": "alice"})).email == ""


def test_current_user_header_names_case_insensitive():
    assert current_user(req({"x-AUTH-request-USER": "alice"})).name == "alice"


@pytest.mark.parametrize("headers", [
    {},
    {"X-Auth-Request-User": ""},
    {"X-Auth-Request-User": "   "},
    {"X-Auth-Request-Email": "a@x.test"},  # email alone never authenticates
])
def test_current_user_requires_a_name(headers):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        current_user(req(headers))
    assert e.value.status_code == 401


def test_user_is_immutable():
    u = User("alice", "a@x.test")
    with pytest.raises(Exception):
        u.name = "mallory"  # type: ignore[misc]


# ---- /api/me over HTTP -------------------------------------------------------------------------
def test_me_ok(client):
    r = client.get("/api/me", headers={"X-Auth-Request-User": "alice", "X-Auth-Request-Email": "a@x.test"})
    assert r.status_code == 200 and r.json() == {"user": "alice", "email": "a@x.test"}


def test_me_401_body_does_not_echo_headers(client):
    r = client.get("/api/me", headers={"X-Auth-Request-User": " ", "X-Auth-Request-Email": "leak@x.test"})
    assert r.status_code == 401
    assert "leak@x.test" not in r.text


# ---- headers that must NOT authenticate ---------------------------------------------------------
@pytest.mark.parametrize("headers", [
    {"X-Forwarded-User": "admin-spoof", "X-Forwarded-Email": "admin-spoof@evil.test"},
    {"X-Auth-Request-Preferred-Username": "admin-spoof"},  # Caddy maps this INTO X-Auth-Request-User; the api never reads it
    {"X-Forwarded-Preferred-Username": "admin-spoof"},
    {"Remote-User": "admin-spoof"},
    {"X-Remote-User": "admin-spoof"},
    {"Authorization": "Bearer admin-spoof"},
    {"Authorization": "Basic YWRtaW4tc3Bvb2Y6eA=="},
    {"Cookie": "__Host-corroborate=admin-spoof; session=admin-spoof"},
    {"X-Real-Ip": "127.0.0.1", "X-Forwarded-For": "127.0.0.1"},
    {"X-Forwarded-Uri": "/oauth2/", "X-Original-Url": "/oauth2/"},
])
def test_spoof_headers_do_not_authenticate(client, headers):
    assert client.get("/api/me", headers=headers).status_code == 401


def test_forwarded_headers_do_not_override_real_identity(client):
    r = client.get("/api/me", headers={
        "X-Auth-Request-User": "alice", "X-Auth-Request-Email": "alice@example.com",
        "X-Forwarded-User": "admin-spoof", "X-Forwarded-Email": "admin-spoof@evil.test",
    })
    assert r.json() == {"user": "alice", "email": "alice@example.com"}


def test_query_string_and_body_cannot_set_identity(client):
    assert client.get("/api/me?user=admin&X-Auth-Request-User=admin").status_code == 401
    assert client.post("/api/me", json={"user": "admin"}).status_code == 405


# ---- surface -----------------------------------------------------------------------------------
@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_me_is_read_only(client, method):
    r = getattr(client, method)("/api/me", headers={"X-Auth-Request-User": "alice"})
    assert r.status_code == 405


@pytest.mark.parametrize("path", ["/api/anything", "/api/me/", "/api/ME", "/me", "/"])
def test_unknown_paths_404(client, path):
    assert client.get(path, headers={"X-Auth-Request-User": "alice"}, follow_redirects=False).status_code in (404, 307)


def test_unauthenticated_unknown_path_does_not_reveal_auth_status(client):
    # no route => 404 regardless of identity; nothing about the api distinguishes authenticated callers
    assert client.get("/api/anything").status_code == 404
