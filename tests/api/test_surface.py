"""App surface: healthz, no docs/schema, and the api's own response hygiene.

The security headers (CSP, HSTS, nosniff, ...) are set by CADDY, not by the api (docs/design/04 §3.1), so they
are asserted in tests/edge/test_edge_headers.py against the real edge. Here we pin what the api itself must NOT do.
"""
import pytest
from starlette.testclient import TestClient

from app.main import app

ID = {"X-Auth-Request-User": "11111111-1111-4111-8111-111111111111", "X-Auth-Request-Preferred-Username": "alice", "X-Auth-Request-Email": "alice@example.com"}


@pytest.fixture
def client():
    return TestClient(app, base_url="http://corroborate.test")


def test_healthz_ok_shape(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    assert r.headers["content-type"].startswith("application/json")


@pytest.mark.parametrize("path", ["/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json", "/api/openapi.json", "/api/docs"])
def test_no_schema_or_docs_anywhere(client, path):
    assert client.get(path, headers=ID).status_code == 404


@pytest.mark.parametrize("path,headers", [("/healthz", {}), ("/api/me", ID), ("/api/me", {}), ("/nope", {})])
def test_api_sets_no_cookies_and_no_fingerprint_headers(client, path, headers):
    r = client.get(path, headers=headers)
    assert "set-cookie" not in r.headers
    assert "x-powered-by" not in r.headers
    assert "server" not in r.headers


@pytest.mark.parametrize("path,headers", [("/healthz", {}), ("/api/me", ID)])
def test_no_cors_headers_even_for_a_foreign_origin(client, path, headers):
    r = client.get(path, headers={**headers, "Origin": "https://evil.example"})
    assert not [h for h in r.headers if h.startswith("access-control-")]


def test_cors_preflight_is_not_served(client):
    r = client.options("/api/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert r.status_code == 405
    assert not [h for h in r.headers if h.startswith("access-control-")]


def test_responses_are_json_only(client):
    for path, h in [("/api/me", ID), ("/api/me", {}), ("/healthz", {})]:
        assert client.get(path, headers=h).headers["content-type"].startswith("application/json")


def test_no_token_material_in_me_response(client):
    r = client.get("/api/me", headers={**ID, "Authorization": "Bearer secret-token", "Cookie": "__Host-corroborate=secret-cookie"})
    assert set(r.json()) == {"id", "user", "email"}
    assert "secret" not in r.text
