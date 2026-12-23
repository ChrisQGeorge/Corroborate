"""TrustedHost behaviour including the /healthz exemption (api/app/main.py StrictHostExceptHealthz)."""
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.main import StrictHostExceptHealthz, app

ID = {"X-Auth-Request-User": "11111111-1111-4111-8111-111111111111", "X-Auth-Request-Preferred-Username": "alice", "X-Auth-Request-Email": "alice@example.com"}


def build(hosts):
    inner = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @inner.get("/healthz")
    def h():
        return {"ok": True}

    @inner.get("/healthz/deep")
    def h2():
        return {"ok": "deep"}

    @inner.get("/api/x")
    def x():
        return {"x": 1}

    inner.add_middleware(StrictHostExceptHealthz, allowed_hosts=hosts)
    return inner


def get(app_, host, path, headers=None):
    return TestClient(app_, base_url=f"http://{host}").get(path, headers=headers or {})


# ---- the real app (dev defaults: corroborate.test, api) ----------------------------------------
@pytest.mark.parametrize("host", ["corroborate.test", "corroborate.test:8443", "api", "api:8000", "CORROBORATE.TEST"])
def test_allowed_hosts_pass(host):
    assert get(app, host, "/api/me", ID).status_code == 200


@pytest.mark.parametrize("host", [
    "evil.example", "localhost", "localhost:8000", "127.0.0.1:8000", "0.0.0.0",
    "corroborate.test.evil.example", "xcorroborate.test", "evil.example#corroborate.test",
    "sub.corroborate.test", "apii",
])
def test_other_hosts_rejected_on_api_routes(host):
    r = get(app, host, "/api/me", ID)
    assert r.status_code == 400
    assert "alice" not in r.text


def test_host_check_runs_before_auth():
    # wrong host + no identity -> 400 (host), not 401 (auth): nothing is learned about auth from a bad host
    assert get(app, "evil.example", "/api/me").status_code == 400


def test_host_check_applies_to_unknown_paths_too():
    assert get(app, "evil.example", "/nope").status_code == 400
    assert get(app, "corroborate.test", "/nope").status_code == 404


# ---- /healthz exemption ------------------------------------------------------------------------
@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "evil.example", "api", "corroborate.test"])
def test_healthz_ignores_host(host):
    r = get(app, host, "/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_healthz_exemption_is_exact():
    a = build(["good.example"])
    assert get(a, "evil.example", "/healthz").status_code == 200
    for path in ["/healthz/deep", "/healthz/", "/Healthz", "/healthzz", "/api/x", "//healthz", "/healthz%2f"]:
        r = get(a, "evil.example", path)
        assert r.status_code == 400, path


def test_healthz_exemption_does_not_open_api_routes_for_good_host_mismatch():
    a = build(["good.example"])
    assert get(a, "good.example", "/api/x").status_code == 200
    assert get(a, "evil.example", "/api/x").status_code == 400


def test_healthz_query_string_is_still_exempt():
    assert get(build(["good.example"]), "evil.example", "/healthz?x=1").status_code == 200


def test_healthz_needs_no_identity_and_leaks_none():
    r = get(app, "localhost:8000", "/healthz", ID)
    assert r.json() == {"ok": True}


def test_healthz_get_only():
    c = TestClient(app, base_url="http://localhost:8000")
    assert c.post("/healthz").status_code == 405


# ---- allow-list shapes -------------------------------------------------------------------------
def test_wildcard_subdomain_pattern_supported_by_middleware():
    a = build(["*.example.com"])
    assert get(a, "foo.example.com", "/api/x").status_code == 200
    assert get(a, "example.com", "/api/x").status_code == 400  # bare apex is not matched by *.
    assert get(a, "foo.example.com.evil", "/api/x").status_code == 400


def test_single_host_allow_list():
    a = build(["only.example"])
    assert get(a, "only.example", "/api/x").status_code == 200
    assert get(a, "api", "/api/x").status_code == 400
