import pytest
from starlette.testclient import TestClient

from app.main import app

SUB = "11111111-1111-4111-8111-111111111111"
H = {"X-Auth-Request-User": SUB, "X-Auth-Request-Preferred-Username": "alice", "X-Auth-Request-Email": "alice@example.com"}


@pytest.fixture
def client():
    return TestClient(app, base_url="http://corroborate.test")


def test_me_missing_header_401(client):
    assert client.get("/api/me").status_code == 401


def test_me_blank_user_401(client):
    assert client.get("/api/me", headers={"X-Auth-Request-User": "  "}).status_code == 401


def test_me_with_headers(client):
    r = client.get("/api/me", headers=H)
    assert r.status_code == 200
    assert r.json() == {"id": SUB, "user": "alice", "email": "alice@example.com"}


def test_bad_host_rejected():
    r = TestClient(app, base_url="http://evil.example").get("/api/me", headers=H)
    assert r.status_code == 400


def test_api_host_allowed():
    assert TestClient(app, base_url="http://api:8000").get("/api/me", headers=H).status_code == 200


def test_healthz_localhost():
    assert TestClient(app, base_url="http://localhost:8000").get("/healthz").json() == {"ok": True}


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_no_docs(client, path):
    assert client.get(path, headers=H).status_code == 404
