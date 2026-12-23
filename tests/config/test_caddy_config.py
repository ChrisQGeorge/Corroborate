"""Structural guards on the ADAPTED Caddy config (caddy adapt --pretty -> JSON), one run per environment overlay.

No off-the-shelf tool: custom test. (Survey in docs/design/08-ai-code-risks.md "Caddyfile linting": only the built-ins exist,
`caddy fmt --diff`, `caddy validate`, `caddy adapt`; those run in tests/scripts/static/caddy.sh. There is no maintained
security linter for Caddyfiles, so the assertions below are the guard.)
Asserting on the adapted JSON, not on Caddyfile text, so reordering, `handle`/`route` rewrites and snippet imports cannot hide a change.
Rule ids follow docs/design/08-ai-code-risks.md (AIR-03/04/12/15/18/22).
"""
import json
import re

import pytest

from conftest import DEPLOYED, dials, gap, request_deletes, uncond, walk

# Every client-supplied identity / proxy header the edge must delete before anything is forwarded (AIR-12).
MUST_STRIP = {
    "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-forwarded-port", "x-forwarded-server", "x-forwarded-prefix",
    "x-forwarded-user", "x-forwarded-email", "x-forwarded-preferred-username", "x-forwarded-groups", "x-forwarded-uri",
    "x-forwarded-method", "x-forwarded-ssl", "x-auth-request-user", "x-auth-request-email", "x-auth-request-preferred-username",
    "x-auth-request-groups", "x-auth-request-access-token", "x-auth-request-redirect", "x-real-ip", "x-original-url",
    "x-original-uri", "x-rewrite-url", "forwarded",
}
# The only identity headers that may reach the api, each under its own name: User is the account id (sub).
ALLOWED_COPY = {"x-auth-request-user", "x-auth-request-email", "x-auth-request-preferred-username"}
APP_ONLY = [{"not": [{"path": ["/auth", "/auth/*"]}]}]  # the one allowed matcher on app headers (Keycloak sends its own)


OPS_LISTEN = [":8081"]  # the operator listener (published on the docker host's loopback only)
PUBLIC_AUTH_PATHS = ["/auth/realms/corroborate/*", "/auth/resources/*", "/auth/robots.txt"]
UNCLEAN = r"^[^?]*(%|;|\\|//|/\.\.?(/|\?|$))"


@pytest.fixture
def server(caddy):
    """The public server (replaces the conftest fixture: there is a second, operator server)."""
    public = [s for s in caddy["apps"]["http"]["servers"].values() if s["listen"] != OPS_LISTEN]
    assert len(public) == 1, "expected exactly one public HTTP server"
    return public[0]


@pytest.fixture
def ops_server(caddy):
    (ops,) = [s for s in caddy["apps"]["http"]["servers"].values() if s["listen"] == OPS_LISTEN]
    return ops


def site_route(server):
    """The host-pinned site route (the catch-all 421 route has no host matcher)."""
    hosted = [r for r in server["routes"] if any("host" in m for m in r.get("match", []))]
    assert len(hosted) == 1, "expected exactly one host-matched site route"
    return hosted[0]


def header_sets(handlers):
    """(name -> list of (value, matcher_chain)) for every response header set anywhere."""
    out = {}
    for h, _, m in handlers:
        if h.get("handler") == "headers":
            for k, v in h.get("response", {}).get("set", {}).items():
                out.setdefault(k.lower(), []).append((v[0], m))
    return out


def hsts_max_age(value):
    mm = re.search(r"max-age=(\d+)", value)
    assert mm, f"HSTS without max-age: {value!r}"
    return int(mm.group(1))


# ---- security headers ----------------------------------------------------------------------------------------------
def test_air_22_hsts_everywhere_and_long_when_deployed(env, handlers):
    sets = header_sets(handlers)
    assert "strict-transport-security" in sets, "no HSTS header set"
    (value, matchers), = sets["strict-transport-security"]
    assert all("not" not in m and "path" not in m for m in matchers), "HSTS must not be path-conditional"
    age = hsts_max_age(value)
    if env == "prod":
        assert age >= 15552000, f"prod HSTS max-age {age} < 6 months"
        assert "includesubdomains" in value.lower()
    else:
        assert age > 0


@pytest.mark.parametrize("name,expected", [
    ("x-content-type-options", "nosniff"),
    ("x-frame-options", "DENY"),
    ("referrer-policy", None),
    ("cross-origin-resource-policy", "same-origin"),
])
def test_air_22_app_headers_present_and_scoped(handlers, name, expected):
    sets = header_sets(handlers)
    assert name in sets, f"{name} not set"
    for value, matchers in sets[name]:
        assert not matchers or [m for m in matchers if "host" not in m] == APP_ONLY, f"{name} scoped by an unexpected matcher: {matchers}"
        if expected:
            assert value == expected
    ref = {v for v, _ in sets.get("referrer-policy", [])}
    assert name != "referrer-policy" or ref <= {"no-referrer", "same-origin", "strict-origin", "strict-origin-when-cross-origin"}


def test_air_22_csp_strict(handlers):
    sets = header_sets(handlers)
    assert "content-security-policy" in sets, "no Content-Security-Policy"
    for csp, _ in sets["content-security-policy"]:
        d = {p.strip().split()[0]: p.strip().split()[1:] for p in csp.split(";") if p.strip()}
        assert d["default-src"] == ["'self'"]
        assert d["script-src"] == ["'self'"], "script-src must be exactly 'self'"
        assert d["frame-ancestors"] == ["'none'"]  # clickjacking: the frame-ancestors half of X-Frame-Options
        assert d["base-uri"] == ["'none'"]
        assert d.get("form-action") == ["'self'"]
        bad = [t for toks in d.values() for t in toks if t.startswith("'unsafe-") or t == "*" or t.startswith("http:")]
        assert not bad, f"weakened CSP tokens: {bad}"


def test_air_22_server_header_removed(handlers):
    assert any(h.get("handler") == "headers" and "Server" in h.get("response", {}).get("delete", []) for h, _, _ in handlers)


# ---- header trust (AIR-12) -----------------------------------------------------------------------------------------
def test_air_12_client_identity_headers_stripped_before_any_proxy(handlers):
    proxies = [(h, pre) for h, pre, _ in handlers if h.get("handler") == "reverse_proxy"]
    assert proxies, "no reverse_proxy found"
    for h, pre in proxies:
        missing = MUST_STRIP - request_deletes(pre)
        assert not missing, f"{dials(h)}: client headers not stripped before proxying: {sorted(missing)}"


def test_air_12_authorization_stripped_for_everything_but_keycloak(handlers):
    for h, pre, _ in handlers:
        if h.get("handler") == "reverse_proxy" and not any(d.startswith("keycloak:") for d in dials(h)):
            own = {x.lower() for x in h.get("headers", {}).get("request", {}).get("delete", [])}  # header_up -Name
            assert "authorization" in request_deletes(pre) | own, f"{dials(h)}: client Authorization header reaches the upstream"


def test_air_12_trusted_proxies_static_and_empty(server):
    tp = server.get("trusted_proxies")
    assert tp == {"source": "static"} or (tp and tp.get("source") == "static" and not tp.get("ranges")), \
        f"trusted_proxies must be static with no ranges (we are the first hop): {tp}"


def test_air_12_strict_sni_host(server):
    assert server.get("strict_sni_host") is True


def test_air_15_only_identity_headers_copied_to_api_unrenamed(handlers):
    fa = [h for h, _, _ in handlers if h.get("handler") == "reverse_proxy" and any(d.startswith("oauth2-proxy:") for d in dials(h)) and h.get("handle_response")]
    assert len(fa) == 1, "expected exactly one forward_auth (reverse_proxy to oauth2-proxy with handle_response)"
    set_names, sources = set(), {}
    for hr in fa[0]["handle_response"]:
        for r in hr.get("routes", []):
            for x in r.get("handle", []):
                if x.get("handler") == "headers":
                    for k, v in x.get("request", {}).get("set", {}).items():
                        set_names.add(k.lower())
                        sources[k.lower()] = v
    assert set_names == ALLOWED_COPY, f"copy_headers drifted: {sorted(set_names)}"
    renamed = {k: v for k, v in sources.items() if [x.lower() for x in v] != [f"{{http.reverse_proxy.header.{k}}}"]}
    assert not renamed, f"identity header filled from another header: {renamed}"
    assert fa[0]["rewrite"] == {"method": "GET", "uri": "/oauth2/auth"}


# ---- auth edge (AIR-15 / AIR-18) -----------------------------------------------------------------------------------
def test_air_15_every_backend_proxy_is_behind_the_host_pin(server):
    """Nothing reaches api/web/oauth2-proxy/keycloak outside the host-matched site route; the catch-all is a bare 421."""
    for r in server["routes"]:
        if r in [site_route(server)]:
            continue
        flat = [h for x in r.get("handle", []) for y in uncond(x) for h in [y]]
        assert not any(h.get("handler") == "reverse_proxy" for h in flat), "backend proxy outside the host pin"
        assert any(h.get("handler") == "static_response" and h.get("status_code") == 421 for h in flat)


def test_air_15_host_pin_answers_421(handlers):
    assert any(h.get("handler") == "static_response" and h.get("status_code") == 421 and any("not" in x and "host" in str(x) for x in m)
               for h, _, m in handlers), "no `not host` -> 421 pin"


def test_air_15_api_only_reachable_after_forward_auth(handlers):
    api = [(h, pre) for h, pre, _ in handlers if h.get("handler") == "reverse_proxy" and any(d.startswith("api:") for d in dials(h))]
    assert len(api) == 1, "exactly one route to the api expected"
    h, pre = api[0]
    gate = [p for p in pre if p.get("handler") == "reverse_proxy" and any(d.startswith("oauth2-proxy:") for d in dials(p)) and p.get("handle_response")]
    assert gate, "api reached without a preceding forward_auth"


def test_air_18_mutating_api_requests_need_csrf_header_and_exact_origin(handlers):
    api = [(h, pre, m) for h, pre, m in handlers if h.get("handler") == "reverse_proxy" and any(d.startswith("api:") for d in dials(h))]
    h, pre, m = api[0]
    # the two CSRF responders live in the same subroute, before the proxy; recover them from the walk
    gates = [(x, mm) for x, _, mm in handlers if x.get("handler") == "static_response" and x.get("status_code") == 403]
    text = json.dumps(gates)
    assert '"X-Requested-With"' in text, "CSRF custom-header gate missing"
    assert '"Origin"' in text, "CSRF Origin gate missing"
    for _, mm in gates:
        for matcher in mm:
            if "method" in matcher:
                assert set(matcher["method"]) == {"POST", "PUT", "PATCH", "DELETE"}


def test_air_15_oauth2_proxy_not_exposed_beyond_oauth2_prefix(handlers):
    for h, _, m in handlers:
        if h.get("handler") == "reverse_proxy" and any(d.startswith("oauth2-proxy:") for d in dials(h)) and not h.get("handle_response"):
            paths = [p for x in m for p in x.get("path", [])]
            assert paths == ["/oauth2/*"], f"oauth2-proxy exposed on {paths}"


def keycloak_proxies(handlers):
    return [(h, pre, m) for h, pre, m in handlers
            if h.get("handler") == "reverse_proxy" and any(d.startswith("keycloak:") for d in dials(h))]


def test_air_15_keycloak_public_paths_are_an_allow_list(handlers):
    (proxy,) = keycloak_proxies(handlers)
    _, _, chain = proxy
    assert [x for x in chain if "path" in x][-1]["path"] == ["/auth/*"]
    before = []
    for h, _, m in handlers:
        if h is proxy[0]:
            break
        if h.get("handler") == "static_response" and h.get("status_code") == 404 and m[:len(chain)] == chain:
            before.append(m[len(chain)])
    assert {"not": [{"path": PUBLIC_AUTH_PATHS}]} in before, "no allow-list in front of the public Keycloak proxy"
    assert {"path": ["/auth/realms/corroborate/clients-registrations*"]} in before
    raw = [m["vars_regexp"]["{http.request.orig_uri}"]["pattern"] for m in before if "vars_regexp" in m]
    assert raw == [UNCLEAN], "the raw request target is not checked"


@pytest.mark.parametrize("target", ["/auth/a%61", "/auth/a;b", "/auth/a\\b", "/auth//a", "/auth/./a", "/auth/../a",
                                    "/auth/a/..", "/auth/a/.?q"])
def test_air_15_unclean_pattern_matches(target):
    assert re.search(UNCLEAN, target)


@pytest.mark.parametrize("target", ["/auth/realms/corroborate/account/", "/auth/resources/x/a.min.js",
                                    "/auth/realms/corroborate/.well-known/openid-configuration",
                                    "/auth/realms/corroborate/protocol/openid-connect/auth?redirect_uri=https%3A%2F%2Fx/.."])
def test_air_15_unclean_pattern_spares_normal_targets(target):
    assert not re.search(UNCLEAN, target)


def test_air_15_auth_lookalikes_do_not_reach_the_spa(handlers):
    (web,) = [(h, m) for h, _, m in handlers
              if h.get("handler") == "reverse_proxy" and any(d.startswith("web:") for d in dials(h))]
    assert any(h.get("handler") == "static_response" and h.get("status_code") == 404
               and any("path_regexp" in x for x in m) for h, _, m in handlers), "no /auth look-alike refusal"


def test_operator_listener_serves_only_keycloak_behind_host_and_source_pins(ops_server):
    ops = list(walk(ops_server["routes"]))
    proxies = [(h, pre) for h, pre, _ in ops if h.get("handler") == "reverse_proxy"]
    assert [dials(h) for h, _ in proxies] == [["keycloak:8080"]]
    missing = MUST_STRIP - request_deletes(proxies[0][1])
    assert not missing, f"client headers not stripped: {sorted(missing)}"
    refused = {}
    for h, _, m in ops:
        if h.get("handler") == "static_response":
            refused[h["status_code"]] = m[-1]
    assert refused[421] == {"not": [{"host": ["localhost", "127.0.0.1"]}]}
    assert list(refused[403]["not"][0]) == ["remote_ip"]
    assert refused[404] == {"not": [{"path": ["/auth/*"]}]}


def test_air_15_keycloak_management_port_and_metrics_health_not_public(handlers):
    for h, _, m in handlers:
        if h.get("handler") == "reverse_proxy":
            assert not any(d.endswith(":9000") for d in dials(h)), "Keycloak management port (health/metrics) proxied"
            paths = [p for x in m for p in x.get("path", [])]
            assert not any(re.search(r"/(metrics|health|q/)", p) for p in paths), f"health/metrics path routed: {paths}"


def test_air_15_keycloak_proxy_pins_forwarded_headers_to_public_values(handlers):
    for h, _, _ in handlers:
        if h.get("handler") == "reverse_proxy" and any(d.startswith("keycloak:") for d in dials(h)):
            s = h["headers"]["request"]["set"]
            assert s["X-Forwarded-Proto"] == ["https"] and "X-Forwarded-Host" in s and "X-Forwarded-Port" in s


# ---- TLS, admin, CORS, size, redirects -----------------------------------------------------------------------------
def test_air_03_no_insecure_skip_verify_anywhere(caddy):
    s = json.dumps(caddy).lower()
    assert "insecure_skip_verify" not in s and "tls_insecure" not in s


def test_air_15_no_internal_issuer_when_deployed(env, caddy):
    s = json.dumps(caddy.get("apps", {}).get("tls", {}))
    if env in DEPLOYED:
        assert '"internal"' not in s and "local_ca" not in s, "staging/prod must not use `tls internal`"
        assert '"module": "acme"' in json.dumps(caddy["apps"]["tls"], indent=1) or '"module":"acme"' in s, "no ACME issuer configured"
    else:
        assert '"internal"' in s, "dev is expected to use the local CA (guards the overlay split)"


def test_air_15_auto_https_not_disabled_wholesale(server):
    ah = server.get("automatic_https", {})
    assert not ah.get("disable"), "automatic_https.disable would turn off certificate management"
    assert not ah.get("disable_certificates")


def test_air_15_admin_endpoint_off_or_localhost(caddy):
    admin = caddy.get("admin", {})
    if admin.get("disabled"):
        return
    listen = admin.get("listen", "localhost:2019")
    assert re.match(r"^(unix/|localhost:|127\.0\.0\.1:|\[::1\]:)", listen), f"admin API listens on {listen}"


def test_air_04_no_cors_headers_at_all(caddy):
    assert "access-control-" not in json.dumps(caddy).lower(), "CORS headers configured; the design is same-origin only"


def test_https_only_no_cleartext_listener_or_redirect_present(env, caddy, server):
    """Single HTTPS port by design (auto_https disable_redirects, no :80). Either a cleartext listener redirects, or none exists."""
    listens = {x.rsplit(":", 1)[-1] for s in caddy["apps"]["http"]["servers"].values() for x in s["listen"]
               if s["listen"] != OPS_LISTEN}
    assert "80" not in listens, "a :80 listener exists; it must redirect to https (add a test) or be removed"
    if env in DEPLOYED:
        assert listens == {"443"}, f"deployed envs must serve only :443 (ACME TLS-ALPN-01), got {listens}"
    assert not server.get("tls_connection_policies") or server["tls_connection_policies"][0].get("default_sni")


def test_air_15_request_body_size_limit(handlers):
    limits = [h for h, _, _ in handlers if h.get("handler") == "request_body" and h.get("max_size")]
    assert limits, "no request_body max_size anywhere"
    assert all(h["max_size"] <= 10 * 1024 * 1024 for h in limits)
    for h, pre, _ in handlers:
        if h.get("handler") == "reverse_proxy":
            assert any(p.get("handler") == "request_body" for p in pre), f"{dials(h)}: proxied without a body cap"


def test_air_15_slow_and_oversized_requests_are_cut_off(server):
    second = 10**9
    assert 0 < server["read_header_timeout"] <= 15 * second
    assert 0 < server["read_timeout"] <= 60 * second
    assert 0 < server["write_timeout"] <= 300 * second
    assert 0 < server["idle_timeout"] <= 300 * second
    assert 0 < server["max_header_bytes"] <= 128 * 1024


def is_limiter(h):
    return h.get("handler") == "reverse_proxy" and dials(h) == ["ratelimit:8080"]


@pytest.mark.parametrize("upstream,check", [("keycloak:", "auth"), ("oauth2-proxy:", "oauth2"), ("api:", "api")])
def test_every_public_dynamic_route_is_rate_limited_first(handlers, upstream, check):
    targets = [(h, pre) for h, pre, _ in handlers if h.get("handler") == "reverse_proxy"
               and any(d.startswith(upstream) for d in dials(h)) and not h.get("handle_response")]
    assert targets
    for h, pre in targets:
        earlier = [p for p in pre if p.get("handler") == "reverse_proxy"]
        assert earlier and is_limiter(earlier[0]), f"{dials(h)}: the limiter is not the first upstream call"
        limiter = earlier[0]
        assert limiter["rewrite"] == {"method": "GET", "uri": f"/check/{check}?"}
        removed = set(limiter["headers"]["request"].get("delete", []))
        assert {"Cookie", "Authorization"} <= removed, "credentials are sent to the limiter"


def test_no_log_credentials_or_header_capture(caddy):
    s = json.dumps(caddy)
    assert "log_credentials" not in s and "include_headers" not in s


def test_no_plugin_content_and_no_stored_api_responses(handlers):
    sets = header_sets(handlers)
    assert all("object-src 'none'" in csp for csp, _ in sets["content-security-policy"])
    assert "no-store" in {v for v, _ in sets.get("cache-control", [])}
