"""Identity from the oauth2-proxy hop (api/app/auth.py) and spoofed-header handling at the api.

The api trusts X-Auth-Request-User/-Preferred-Username/-Email because only oauth2-proxy (via Caddy) can reach it. These tests pin
what it reads, what it ignores, and that nothing else (forwarded-*, bearer tokens, cookies) can authenticate.
"""
from dataclasses import FrozenInstanceError

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from starlette.testclient import TestClient

from app.auth import User, current_user
from app.main import app


SUB = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-2222222222ab"
ID = {"X-Auth-Request-User": SUB, "X-Auth-Request-Preferred-Username": "alice", "X-Auth-Request-Email": "alice@example.com"}


@pytest.fixture
def client():
    return TestClient(app, base_url="http://corroborate.test")


def req(headers) -> Request:
    pairs = headers.items() if isinstance(headers, dict) else headers
    raw = [(k.lower().encode(), v.encode()) for k, v in pairs]
    return Request({"type": "http", "headers": raw, "method": "GET", "path": "/"})


def refused(headers) -> None:
    with pytest.raises(HTTPException) as e:
        current_user(req(headers))
    assert e.value.status_code == 401


# ---- current_user (unit) -----------------------------------------------------------------------
def test_current_user_reads_sub_username_and_email():
    assert current_user(req(ID)) == User(SUB, "alice", "alice@example.com")


def test_current_user_strips_whitespace():
    u = current_user(req({"X-Auth-Request-User": f"  {SUB} \t", "X-Auth-Request-Preferred-Username": " alice ",
                          "X-Auth-Request-Email": " a@x.test "}))
    assert u == User(SUB, "alice", "a@x.test")


def test_current_user_username_and_email_optional():
    assert current_user(req({"X-Auth-Request-User": SUB})) == User(SUB, "", "")


def test_current_user_header_names_case_insensitive():
    assert current_user(req({"x-AUTH-request-USER": SUB})).sub == SUB


@pytest.mark.parametrize("headers", [
    {},
    {"X-Auth-Request-User": ""},
    {"X-Auth-Request-User": "   "},
    {"X-Auth-Request-Email": "a@x.test"},  # email alone never authenticates
    {"X-Auth-Request-Preferred-Username": "alice"},  # nor does a username
    {"X-Auth-Request-Preferred-Username": OTHER},  # not even one shaped like an id
    {"X_Auth_Request_User": OTHER},
])
def test_current_user_requires_the_sub_header(headers):
    refused(headers)


@pytest.mark.parametrize("value", [
    "alice",
    "alice@example.com",
    OTHER.upper(),
    f"{{{OTHER}}}",
    f"urn:uuid:{OTHER}",
    OTHER.replace("-", ""),
    f"{OTHER},{SUB}",
    f"{OTHER}, {OTHER}",
    f"{OTHER}x",
])
def test_current_user_rejects_a_non_canonical_id(value):
    refused({"X-Auth-Request-User": value})


@pytest.mark.parametrize("values", [(SUB, OTHER), (OTHER, SUB), (SUB, SUB), (SUB, "")])
def test_current_user_rejects_a_repeated_id_header(values):
    refused([("X-Auth-Request-User", v) for v in values])


def test_username_header_cannot_set_the_id():
    u = current_user(req({"X-Auth-Request-User": SUB, "X-Auth-Request-Preferred-Username": OTHER}))
    assert (u.sub, u.username) == (SUB, OTHER)


def test_same_username_with_another_sub_is_another_identity():
    a = current_user(req({"X-Auth-Request-User": SUB, "X-Auth-Request-Preferred-Username": "alice"}))
    b = current_user(req({"X-Auth-Request-User": OTHER, "X-Auth-Request-Preferred-Username": "alice"}))
    assert a.sub != b.sub and a != b


def test_user_is_immutable():
    u = User(SUB, "alice", "a@x.test")
    with pytest.raises(FrozenInstanceError):
        u.sub = OTHER  # type: ignore[misc]


# ---- /api/me over HTTP -------------------------------------------------------------------------
def test_me_ok(client):
    r = client.get("/api/me", headers=ID)
    assert r.status_code == 200 and r.json() == {"id": SUB, "user": "alice", "email": "alice@example.com"}


@pytest.mark.parametrize("user", [" ", "alice"])
def test_me_401_body_does_not_echo_headers(client, user):
    r = client.get("/api/me", headers={"X-Auth-Request-User": user, "X-Auth-Request-Email": "leak@x.test"})
    assert r.status_code == 401
    assert r.json() == {"detail": "unauthenticated"}


# ---- headers that must NOT authenticate ---------------------------------------------------------
@pytest.mark.parametrize("headers", [
    {"X-Forwarded-User": "admin-spoof", "X-Forwarded-Email": "admin-spoof@evil.test"},
    {"X-Auth-Request-Preferred-Username": "admin-spoof"},  # display only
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
        **ID,
        "X-Forwarded-User": "admin-spoof", "X-Forwarded-Email": "admin-spoof@evil.test",
    })
    assert r.json() == {"id": SUB, "user": "alice", "email": "alice@example.com"}


def test_query_string_and_body_cannot_set_identity(client):
    assert client.get("/api/me?user=admin&X-Auth-Request-User=admin").status_code == 401
    assert client.post("/api/me", json={"user": "admin"}).status_code == 405


# ---- surface -----------------------------------------------------------------------------------
@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_me_is_read_only(client, method):
    r = getattr(client, method)("/api/me", headers={"X-Auth-Request-User": SUB})
    assert r.status_code == 405


@pytest.mark.parametrize("path", ["/api/anything", "/api/me/", "/api/ME", "/me", "/"])
def test_unknown_paths_404(client, path):
    assert client.get(path, headers={"X-Auth-Request-User": SUB}, follow_redirects=False).status_code in (404, 307)


def test_unauthenticated_unknown_path_does_not_reveal_auth_status(client):
    # no route => 404 regardless of identity; nothing about the api distinguishes authenticated callers
    assert client.get("/api/anything").status_code == 404
