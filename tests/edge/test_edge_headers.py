"""Edge response hygiene (docs/design/04 §3.1, Caddyfile §3). Marked `edge`; same env as test_edge_spoof.py.

Caddy sets the security headers; the api sets none of its own. Asserted on an UNAUTHENTICATED 401 from /api/me
and on the SPA root, so no session is needed.
"""
import pytest

pytestmark = pytest.mark.edge

ALL_PATHS = ["/", "/api/me"]
APP_ONLY = {  # everything except /auth (Keycloak sets its own CSP/X-Frame-Options)
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "x-frame-options": "DENY",
    "cross-origin-resource-policy": "same-origin",
}


@pytest.mark.parametrize("path", ALL_PATHS)
def test_hsts_and_coop_everywhere(client, path):
    r = client.get(path)
    assert "max-age=" in r.headers["strict-transport-security"]
    assert r.headers["cross-origin-opener-policy"] == "same-origin"
    assert "camera=()" in r.headers["permissions-policy"]


@pytest.mark.parametrize("path", ALL_PATHS)
@pytest.mark.parametrize("name,value", APP_ONLY.items())
def test_app_headers(client, path, name, value):
    assert client.get(path).headers[name] == value


@pytest.mark.parametrize("path", ALL_PATHS)
def test_csp_is_strict(client, path):
    csp = client.get(path).headers["content-security-policy"]
    for needed in ("default-src 'self'", "script-src 'self'", "frame-ancestors 'none'", "base-uri 'none'", "form-action 'self'"):
        assert needed in csp
    for banned in ("unsafe-inline", "unsafe-eval", "*", "http:"):
        assert banned not in csp.replace("'self'", "")


@pytest.mark.parametrize("path", ALL_PATHS + ["/auth/"])
def test_no_server_banner(client, path):
    assert "server" not in client.get(path).headers


def test_unknown_host_is_421_or_400_and_carries_no_app_body(client):
    r = client.get("/", headers={"Host": "evil.example"})
    assert r.status_code in (400, 421)
    assert "<html" not in r.text.lower()


def test_client_set_forwarded_headers_do_not_change_host_pin(client):
    r = client.get("/api/me", headers={"X-Forwarded-Host": "evil.example", "X-Forwarded-Proto": "http"})
    assert r.status_code == 401
