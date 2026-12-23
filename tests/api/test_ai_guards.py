"""AI-code failure-mode guards for the api (docs/design/08-ai-code-risks.md: AIR-04, 06, 09, 12, 21, and secrets-in-config).

Each guard is a function `violations_*(app) -> list[str]`. The real app must produce NO violations, and a
parametrized negative test builds a throwaway app that commits exactly the sin and proves the guard fires
(a guard that cannot fail is decoration). test_surface/test_auth/test_host/test_config already pin the concrete
behaviour of today's two routes; this file pins the *class* of mistake so a NEW route, middleware or setting
cannot reintroduce it.
"""
import re
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.routing import APIRoute
from pydantic_settings import BaseSettings
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.routing import Mount, Route
from starlette.testclient import TestClient

import app as app_pkg
from access_matrix import ACCESS
from app.auth import current_user
from app.config import Settings
from app.main import StrictHostExceptHealthz, app

HOST = "corroborate.test"

# ---- allow-lists: every entry needs a reason (design 08 AIR-06). Adding a route here is a security decision. -----
# Public routes are the "public" rows of the role table, so there is one list (tests/api/access_matrix.py).
PUBLIC_ROUTES: dict[tuple[str, str], str] = {
    (path, method): row.reason for (method, path), row in ACCESS.items() if row.rule == "public"
}
# Headers the api may read from the request. Anything else (X-Forwarded-*, X-Real-Ip, Forwarded) would be a new trust decision.
TRUSTED_REQUEST_HEADERS = {
    "x-auth-request-user": "set only by oauth2-proxy via Caddy copy_headers (docs/design/04, 05)",
    "x-auth-request-preferred-username": "same hop as above; display only",
    "x-auth-request-email": "same hop as above; display only",
}
# Settings whose NAME looks secret-bearing must never have a non-empty default. Exceptions need a reason.
SECRET_DEFAULT_ALLOWLIST: dict[str, str] = {}
SECRET_NAME = re.compile(r"secret|token|password|passwd|api_?key|private_?key|credential|cookie", re.I)
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


# ---- helpers -------------------------------------------------------------------------------------------------
def iter_routes(routes, prefix=""):
    """Every concrete (path, method, route) including routers included via include_router and Mount()ed sub-apps."""
    for r in routes:
        if isinstance(r, Mount):
            sub = getattr(r.app, "routes", None)
            if sub is None:  # an opaque mounted ASGI app cannot be walked: report it as a route so it needs an explicit decision
                yield f"{prefix}{r.path}/*", "ANY", r
            else:
                yield from iter_routes(sub, prefix + r.path)
        elif isinstance(r, (APIRoute, Route)):
            for m in sorted((r.methods or {"GET"}) & METHODS):
                yield prefix + r.path, m, r
        else:  # WebSocketRoute and anything else: not covered by an HTTP auth test, so force a decision
            yield prefix + getattr(r, "path", "?"), "ANY", r


def fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def depends_on(route, fn) -> bool:
    def walk(dep):
        return any(d.call is fn or walk(d) for d in dep.dependencies)
    dep = getattr(route, "dependant", None)
    return dep is not None and walk(dep)


def middleware_classes(a):
    return [m.cls for m in a.user_middleware]


def python_sources():
    return sorted(Path(app_pkg.__file__).parent.rglob("*.py"))


# ---- guards (each returns a list of human-readable violations) ---------------------------------------------------
def violations_route_auth(a, allow=PUBLIC_ROUTES):
    out = []
    client = TestClient(a, base_url=f"http://{HOST}", raise_server_exceptions=False)
    for path, method, route in iter_routes(a.routes):
        if (path, method) in allow:
            continue
        if method == "ANY":
            out.append(f"{path}: route/mount type cannot be auth-tested; add it to PUBLIC_ROUTES with a reason or remove it")
            continue
        if not path.startswith("/api/"):
            out.append(f"{method} {path}: outside /api/* (Caddy forwards only /api/*, so this is either dead or a bypass)")
        if not depends_on(route, current_user):
            out.append(f"{method} {path}: current_user is not in its dependency tree")
        for label, headers in [
            ("no credentials", {}),
            ("blank identity", {"X-Auth-Request-User": "  "}),
            ("bearer token", {"Authorization": "Bearer not-a-real-token"}),
            ("forwarded spoof", {"X-Forwarded-User": "admin", "X-Forwarded-Email": "admin@evil.test", "Remote-User": "admin"}),
            ("email only", {"X-Auth-Request-Email": "admin@evil.test"}),
        ]:
            r = client.request(method, fill(path), headers=headers)
            if r.status_code not in (401, 403, 405, 422) or r.status_code == 200:
                out.append(f"{method} {path} [{label}]: got {r.status_code}, expected 401/403")
            # 422 = body validation ran BEFORE auth for a body-taking route: that leaks schema to anonymous callers
            if r.status_code == 422:
                out.append(f"{method} {path} [{label}]: 422 before auth (validation must not precede authentication)")
    return out


def violations_cors(a):
    out = []
    for m in a.user_middleware:
        if m.cls is CORSMiddleware or (isinstance(m.cls, type) and issubclass(m.cls, CORSMiddleware)):
            origins = m.kwargs.get("allow_origins") or []
            creds = m.kwargs.get("allow_credentials", False)
            if "*" in origins:
                out.append(f"CORSMiddleware with wildcard origin (credentials={creds})")
            elif m.kwargs.get("allow_origin_regex"):
                out.append("CORSMiddleware with allow_origin_regex")
            else:
                out.append("CORSMiddleware present: the design is same-origin only (docs/design/04); remove it or update the design first")
    return out


def violations_trusted_host(a):
    out = []
    hosts = None
    for m in a.user_middleware:
        if m.cls is StrictHostExceptHealthz or m.cls is TrustedHostMiddleware:
            hosts = m.kwargs.get("allowed_hosts")
    if hosts is None:
        return ["no TrustedHostMiddleware / StrictHostExceptHealthz installed"]
    if not hosts:
        out.append("allowed_hosts is empty")
    out += [f"allowed_hosts contains wildcard {h!r}" for h in hosts if h == "*" or h.startswith("*")]
    return out


def violations_debug_docs(a):
    out = []
    if a.debug:
        out.append("app.debug is True")
    for attr in ("docs_url", "redoc_url", "openapi_url"):
        if getattr(a, attr) is not None:
            out.append(f"{attr}={getattr(a, attr)!r} (policy: no schema/docs in ANY environment)")
    client = TestClient(a, base_url=f"http://{HOST}", raise_server_exceptions=False)
    for p in ("/docs", "/redoc", "/openapi.json", "/api/openapi.json", "/api/docs"):
        if client.get(p, headers={"X-Auth-Request-User": "11111111-1111-4111-8111-111111111111"}).status_code != 404:
            out.append(f"GET {p} is served")
    return out


def violations_error_leak(a, boom_path):
    """Hit a route that raises; the body must be generic, with no traceback, path, module or exception text."""
    client = TestClient(a, base_url=f"http://{HOST}", raise_server_exceptions=False)
    r = client.get(boom_path, headers={"X-Auth-Request-User": "11111111-1111-4111-8111-111111111111"})
    out = []
    if r.status_code != 500:
        out.append(f"expected 500 from the failing route, got {r.status_code}")
    needles = ["Traceback", "File \"", ".py", "RuntimeError", "CANARY-SECRET", "site-packages", "/srv/"]
    out += [f"500 body leaks {n!r}" for n in needles if n in r.text]
    return out


def violations_header_reads(sources: dict[str, str]):
    out = []
    pat = re.compile(r"""headers(?:\.get|\.getlist)?\s*[\[\(]\s*["']([^"']+)["']|["'](x-forwarded-[a-z-]+|x-real-ip|forwarded|x-original-[a-z-]+|remote-user)["']""", re.I)
    for name, src in sources.items():
        for m in pat.finditer(src):
            h = (m.group(1) or m.group(2)).lower()
            if h not in TRUSTED_REQUEST_HEADERS:
                out.append(f"{name}: reads request header {h!r} which is not in TRUSTED_REQUEST_HEADERS")
    for name, src in sources.items():
        if re.search(r"request\.client|ProxyHeadersMiddleware|forwarded_allow_ips|proxy_headers", src):
            out.append(f"{name}: uses client address / proxy-headers machinery (forwarded-header trust)")
    return out


def violations_secret_defaults(settings_cls: type[BaseSettings], allow=SECRET_DEFAULT_ALLOWLIST):
    out = []
    for name, f in settings_cls.model_fields.items():
        if not SECRET_NAME.search(name) or name in allow:
            continue
        d = f.get_default(call_default_factory=True) if not f.is_required() else None
        if d not in (None, "", [], {}):
            out.append(f"setting {name!r} defaults to a non-empty value")
    return out


# ---- the REAL app must be clean --------------------------------------------------------------------------------
def test_air_06_every_route_requires_auth_or_is_allowlisted():
    assert violations_route_auth(app) == []


def test_air_06_allowlist_entries_exist_and_have_reasons():
    present = {(p, m) for p, m, _ in iter_routes(app.routes)}
    for key, reason in PUBLIC_ROUTES.items():
        assert key in present, f"stale allow-list entry {key}: remove it"
        assert len(reason) > 20, f"{key} needs a real reason"


def test_air_06_route_walk_sees_every_route():
    # guards against the walker silently seeing nothing (which would make the auth test vacuous)
    seen = {(p, m) for p, m, _ in iter_routes(app.routes)}
    assert ("/api/me", "GET") in seen and ("/healthz", "GET") in seen


def test_air_04_no_cors():
    assert violations_cors(app) == []


def test_air_04_no_cors_headers_on_any_route_for_foreign_origin():
    client = TestClient(app, base_url=f"http://{HOST}", raise_server_exceptions=False)
    for path, method, _ in iter_routes(app.routes):
        r = client.request(method, fill(path), headers={"Origin": "https://evil.example"})
        assert not [h for h in r.headers if h.startswith("access-control-")], (method, path)


def test_air_09_trusted_host_present_without_wildcard():
    assert violations_trusted_host(app) == []


def test_air_09_no_debug_no_docs():
    assert violations_debug_docs(app) == []


def test_air_09_docs_policy_is_the_same_in_every_environment(monkeypatch):
    # main.py hardcodes docs off; if someone makes it env-conditional (e.g. docs in dev) this forces a decision.
    src = (Path(app_pkg.__file__).parent / "main.py").read_text()
    assert re.search(r"FastAPI\([^)]*docs_url=None[^)]*redoc_url=None[^)]*openapi_url=None", src), \
        "FastAPI(...) must pass docs_url=None, redoc_url=None, openapi_url=None unconditionally"
    assert not re.search(r"debug\s*=\s*(True|settings|get_settings|os\.)", src)
    assert "reload" not in src


def test_air_21_internal_errors_are_generic(monkeypatch):
    def boom():
        raise RuntimeError("CANARY-SECRET /srv/app/auth.py db password=hunter2")
    app.dependency_overrides[current_user] = boom
    try:
        assert violations_error_leak(app, "/api/me") == []
    finally:
        app.dependency_overrides.pop(current_user, None)


def test_air_12_only_oauth2_proxy_headers_are_read():
    sources = {p.name: p.read_text() for p in python_sources()}
    assert sources, "found no api sources to scan"
    assert violations_header_reads(sources) == []


def test_air_12_forwarded_headers_cannot_steer_the_host_check():
    c_good = TestClient(app, base_url=f"http://{HOST}")
    c_bad = TestClient(app, base_url="http://evil.example")
    ID = {"X-Auth-Request-User": "11111111-1111-4111-8111-111111111111"}
    # a good Host stays good whatever X-Forwarded-Host claims, and a bad Host cannot be laundered by it
    assert c_good.get("/api/me", headers={**ID, "X-Forwarded-Host": "evil.example", "Forwarded": "host=evil.example"}).status_code == 200
    for h in ({"X-Forwarded-Host": HOST}, {"Forwarded": f"host={HOST}"}, {"X-Original-Host": HOST}, {"X-Forwarded-Proto": "https", "X-Forwarded-Host": HOST}):
        assert c_bad.get("/api/me", headers={**ID, **h}).status_code == 400, h


@pytest.mark.parametrize("h", [
    {"X-Forwarded-User": "alice", "X-Forwarded-Email": "alice@example.com"},
    {"X-Forwarded-Preferred-Username": "alice"},
    {"X-Auth-Request-Preferred-Username": "alice"},
    {"X-Auth-Request-Access-Token": "alice"},
    {"X-Auth-Request-Groups": "admin"},
    {"X-Auth-Request-Email": "alice@example.com"},
])
def test_air_12_only_the_user_header_authenticates(h):
    c = TestClient(app, base_url=f"http://{HOST}")
    assert c.get("/api/me", headers=h).status_code == 401


def test_air_12_forwarded_for_does_not_change_the_response():
    c = TestClient(app, base_url=f"http://{HOST}")
    ID = {"X-Auth-Request-User": "11111111-1111-4111-8111-111111111111", "X-Auth-Request-Email": "a@x.test"}
    base = c.get("/api/me", headers=ID)
    spoof = c.get("/api/me", headers={**ID, "X-Forwarded-For": "127.0.0.1", "X-Real-Ip": "127.0.0.1", "X-Forwarded-Proto": "http"})
    assert (base.status_code, base.json()) == (spoof.status_code, spoof.json())


def test_air_02_settings_never_default_a_secret_to_a_literal():
    assert violations_secret_defaults(Settings) == []
    s = Settings()
    for name in Settings.model_fields:
        if SECRET_NAME.search(name):
            assert getattr(s, name) in (None, "", [], {}), name


def test_air_02_no_secret_literals_in_api_source():
    pat = re.compile(r"""(?i)\b\w*(secret|password|passwd|api_?key|token)\w*\s*[:=]\s*["'][^"'\s]{6,}["']""")
    hits = [f"{p.name}:{i}" for p in python_sources() for i, line in enumerate(p.read_text().splitlines(), 1) if pat.search(line)]
    assert hits == []


# ---- mutation proofs: the same guards MUST fire on a deliberately bad app ----------------------------------------
def good_app() -> FastAPI:
    a = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    a.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST])

    @a.get("/api/ok")
    def ok(user=Depends(current_user)):
        return {"u": user.name}

    @a.get("/healthz")
    def h():
        return {"ok": True}

    return a


def mut_unauth_route(a):
    @a.get("/api/oops")
    def oops():
        return {"data": "everything"}


def mut_route_outside_api(a):
    @a.get("/admin")
    def admin(user=Depends(current_user)):
        return {}


def mut_auth_that_returns_200_anyway(a):
    @a.get("/api/fake")
    def fake(user=Depends(lambda: "anyone")):
        return {}


def mut_mount_opaque(a):
    async def asgi(scope, receive, send):
        pass
    a.mount("/files", asgi)


@pytest.mark.parametrize("mutate", [mut_unauth_route, mut_route_outside_api, mut_auth_that_returns_200_anyway,
                                    mut_mount_opaque])
def test_mutation_route_auth_guard_fires(mutate):
    a = good_app()
    assert violations_route_auth(a, allow={("/healthz", "GET"): "probe"}) == []
    mutate(a)
    assert violations_route_auth(a, allow={("/healthz", "GET"): "probe"}), mutate.__name__


def test_mutation_allowlist_is_exact():
    a = good_app()
    allow = {("/healthz", "GET"): "probe"}
    assert violations_route_auth(a, allow) == []

    @a.post("/healthz")  # same path, different method: must not inherit the GET exemption
    def sneaky():
        return {}

    assert violations_route_auth(a, allow)


@pytest.mark.parametrize("kwargs", [
    {"allow_origins": ["*"], "allow_credentials": True},
    {"allow_origins": ["*"]},
    {"allow_origins": ["https://x.example"]},
    {"allow_origins": [], "allow_origin_regex": r".*"},
])
def test_mutation_cors_guard_fires(kwargs):
    a = good_app()
    assert violations_cors(a) == []
    a.add_middleware(CORSMiddleware, **kwargs)
    assert violations_cors(a)


@pytest.mark.parametrize("hosts", [["*"], ["*.example.com"], []])
def test_mutation_trusted_host_guard_fires(hosts):
    a = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    a.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts or ["placeholder"])
    a.user_middleware[0].kwargs["allowed_hosts"] = hosts
    assert violations_trusted_host(a)
    assert violations_trusted_host(FastAPI()), "no host middleware at all must be flagged"
    assert violations_trusted_host(good_app()) == []


@pytest.mark.parametrize("make", [
    lambda: FastAPI(debug=True, docs_url=None, redoc_url=None, openapi_url=None),
    lambda: FastAPI(),  # default docs/openapi on
    lambda: FastAPI(docs_url=None, redoc_url=None),  # openapi.json still served
])
def test_mutation_debug_docs_guard_fires(make):
    assert violations_debug_docs(good_app()) == []
    assert violations_debug_docs(make())


def test_mutation_error_leak_guard_fires():
    from fastapi.responses import JSONResponse
    import traceback

    def build(leaky: bool):
        a = good_app()

        @a.get("/boom")
        def boom():
            raise RuntimeError("CANARY-SECRET in /srv/app/x.py")

        if leaky:
            @a.exception_handler(Exception)
            async def handler(request, exc):
                return JSONResponse({"detail": str(exc), "trace": traceback.format_exc()}, status_code=500)
        return a

    assert violations_error_leak(build(False), "/boom") == []
    assert violations_error_leak(build(True), "/boom")


@pytest.mark.parametrize("src", [
    'ip = request.headers.get("x-forwarded-for")',
    'h = request.headers["X-Real-IP"]',
    'u = request.headers.get("x-forwarded-user")',
    'x = "forwarded"',
    'ip = request.client.host',
    'uvicorn.run(app, forwarded_allow_ips="*")',
    'app.add_middleware(ProxyHeadersMiddleware)',
])
def test_mutation_header_trust_guard_fires(src):
    assert violations_header_reads({"ok.py": 'u = request.headers.get("x-auth-request-user")'}) == []
    assert violations_header_reads({"bad.py": src})


@pytest.mark.parametrize("field,default", [("cookie_secret", "changeme"), ("api_key", "dev-key"), ("db_password", "postgres"),
                                           ("oidc_client_secret", "s3cret")])
def test_mutation_secret_default_guard_fires(field, default):
    ns = type("Bad", (BaseSettings,), {"__annotations__": {field: str}, field: default})
    assert violations_secret_defaults(ns)
    ok = type("Ok", (BaseSettings,), {"__annotations__": {field: str | None}, field: None})
    assert violations_secret_defaults(ok) == []
    required = type("Req", (BaseSettings,), {"__annotations__": {field: str}})
    assert violations_secret_defaults(required) == []
