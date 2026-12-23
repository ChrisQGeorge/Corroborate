"""Access rules of the API (docs/design/04 §3.4, §6): every route declares one and has a row in the role table.

`violations_access_table(app, table)` compares the two. The negative tests below it show that each kind of omission is
reported, on throwaway apps.
"""
import os
import subprocess
import sys

import pytest
from fastapi import APIRouter, Depends, FastAPI, WebSocket
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute, iter_route_contexts
from starlette.testclient import TestClient

from access_matrix import ACCESS, ROLES, Rule, everyone, identity_for
from app.access import ATTRIBUTE, AUTHENTICATED, PUBLIC, Access, declare
from app.auth import current_user
from app.main import app
from test_ai_guards import HOST, depends_on, fill


def walk(a):
    """(method, path, context) for every route; method is "ANY" for anything that is not a plain API route."""
    for context in iter_route_contexts(a.routes):
        if isinstance(context.original_route, APIRoute):
            for method in sorted(context.methods):
                yield method, context.path, context
        else:
            yield "ANY", context.path or "?", context
    for context in iter_route_contexts(list(a.router._iter_low_priority_routes())):  # frontends are not in app.routes
        yield "ANY", context.path or "?", context


def violations_access_table(a, table):
    out, seen = [], set()
    for method, path, context in walk(a):
        where = f"{method} {path}"
        if method == "ANY":
            out.append(f"{where}: mounts, websockets and non-API routes cannot declare access")
            continue
        seen.add((method, path))
        declared = getattr(context.endpoint, ATTRIBUTE, None)
        row = table.get((method, path))
        if declared is None:
            out.append(f"{where}: no declared access rule (app.access.declare)")
        if row is None:
            out.append(f"{where}: no row in the access table")
        if declared is None or row is None:
            continue
        if (declared.rule, declared.relation, declared.object_kind) != (row.rule, row.relation, row.object_kind):
            out.append(f"{where}: the declared rule differs from the table row")
        if declared.rule != "public" and not depends_on(context, current_user):
            out.append(f"{where}: declared {declared.rule!r} but current_user is not in its dependency tree")
    for (method, path), row in table.items():
        where = f"{method} {path}"
        if (method, path) not in seen:
            out.append(f"{where}: table row without a route")
        if set(row.expect) != set(ROLES):
            out.append(f"{where}: expect must name every role and no other (missing {sorted(set(ROLES) - set(row.expect))})")
        if row.rule == "public" and len(row.reason) <= 20:
            out.append(f"{where}: a public row needs a reason")
        if row.rule != "public" and row.expect.get("anonymous") not in (401, 403):
            out.append(f"{where}: anonymous must be refused on a route that is not public")
        if row.rule == "check" and not (row.relation and row.object_kind):
            out.append(f"{where}: a check row needs a relation and an object kind")
    return out


def request(a, method, path, role):
    client = TestClient(a, base_url=f"http://{HOST}", raise_server_exceptions=False)
    return client.request(method, fill(path), headers=identity_for(role))


# ---- the real app ------------------------------------------------------------------------------------------------
def test_every_route_declares_access_and_has_a_row():
    assert violations_access_table(app, ACCESS) == []


@pytest.mark.parametrize("role,method,path", [
    pytest.param(role, method, path, id=f"{role}-{method}-{path}") for method, path in ACCESS for role in ROLES
])
def test_matrix(role, method, path):
    row = ACCESS[(method, path)]
    if row.rule == "check":
        pytest.fail("a check row needs a fake authorisation client wired into this test")
    assert request(app, method, path, role).status_code == row.expect[role]


@pytest.mark.parametrize("role", ["anonymous", "user", "admin"])
def test_unlisted_path_and_method_denied(role):
    for path in ("/api/x", "/api", "/api/me/x", "/api/admin"):
        for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
            assert request(app, method, path, role).status_code == 404, (method, path)
    for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
        assert request(app, method, "/api/me", role).status_code == 405, method


# ---- each omission is reported -----------------------------------------------------------------------------------
TABLE = {("GET", "/api/ok"): Rule("authenticated", {**everyone(200), "anonymous": 401})}


def sample() -> FastAPI:
    a = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @a.get("/api/ok")
    @declare(AUTHENTICATED)
    def ok(user=Depends(current_user)):
        return {}

    return a


def add_unlisted(a, *, path="/api/new", access=AUTHENTICATED, methods=("POST",)):
    def new(user=Depends(current_user)):
        return {}
    a.add_api_route(path, declare(access)(new) if access else new, methods=list(methods))


def mount(a):
    a.mount("/files", FastAPI())


def websocket(a):
    @a.websocket("/api/ws")
    async def ws(socket: WebSocket):
        await socket.close()


def plain_route(a):
    a.add_route("/api/plain", lambda request: None)


def included_router(a):
    router = APIRouter(prefix="/things")

    @router.get("/{thing}")
    def thing(thing: str):
        return {}

    a.include_router(router, prefix="/api")


def frontend(a):
    a.frontend("/ui", directory=".", check_dir=False)


def undeclared(a):
    add_unlisted(a, access=None)


@pytest.mark.parametrize("change,needle", [
    (undeclared, "POST /api/new: no declared access rule"),
    (add_unlisted, "POST /api/new: no row"),
    (lambda a: add_unlisted(a, methods=("HEAD",)), "HEAD /api/new: no row"),
    (lambda a: add_unlisted(a, methods=("OPTIONS",)), "OPTIONS /api/new: no row"),
    (included_router, "GET /api/things/{thing}: no declared access rule"),
    (mount, "ANY /files"),
    (websocket, "ANY /api/ws"),
    (plain_route, "ANY /api/plain"),
    (frontend, "ANY "),
])
def test_unlisted_route_is_reported(change, needle):
    a = sample()
    assert violations_access_table(a, TABLE) == []
    change(a)
    assert any(needle in v for v in violations_access_table(a, TABLE)), violations_access_table(a, TABLE)


ROW = TABLE[("GET", "/api/ok")]


@pytest.mark.parametrize("table,needle", [
    ({**TABLE, ("GET", "/api/gone"): ROW}, "table row without a route"),
    ({("GET", "/api/ok"): Rule("authenticated", {r: s for r, s in ROW.expect.items() if r != "blocked"})},
     "missing ['blocked']"),
    ({("GET", "/api/ok"): Rule("authenticated", {**ROW.expect, "extra": 200})}, "every role and no other"),
    ({("GET", "/api/ok"): Rule("authenticated", everyone(200))}, "anonymous must be refused"),
    ({("GET", "/api/ok"): Rule("public", everyone(200))}, "a public row needs a reason"),
    ({("GET", "/api/ok"): Rule("check", ROW.expect)}, "needs a relation"),
    ({("GET", "/api/ok"): Rule("check", ROW.expect, relation="can_edit", object_kind="fork")}, "differs"),
])
def test_bad_table_is_reported(table, needle):
    assert any(needle in v for v in violations_access_table(sample(), table)), violations_access_table(sample(), table)


def test_declared_rule_without_the_dependency_is_reported():
    a = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @a.get("/api/ok")
    @declare(AUTHENTICATED)
    def ok():
        return {}

    assert any("current_user is not" in v for v in violations_access_table(a, TABLE))


@pytest.mark.parametrize("kwargs", [
    {"rule": "anyone"},
    {"rule": "check"},
    {"rule": "check", "relation": "can_edit"},
    {"rule": "public", "relation": "can_edit", "object_kind": "fork"},
])
def test_an_incomplete_declaration_is_refused(kwargs):
    with pytest.raises(ValueError):
        Access(**kwargs)


def test_public_declaration():
    assert (PUBLIC.rule, AUTHENTICATED.rule) == ("public", "authenticated")


# ---- what a route walk cannot see ----------------------------------------------------------------------------------
def test_no_middleware_beyond_the_host_check():
    """Middleware can answer a path that has no route, and so no declared rule."""
    assert [m.cls.__name__ for m in app.user_middleware] == ["StrictHostExceptHealthz"]


def test_no_route_takes_query_parameters():
    """A query parameter can change whose data is returned without changing any status in the role table."""
    paths = get_openapi(title="walk", version="0", routes=app.routes)["paths"]
    found = [(path, p["name"]) for path, operations in paths.items() for operation in operations.values()
             for p in operation.get("parameters", []) if p["in"] == "query"]
    assert found == []


@pytest.mark.parametrize("environment", ["staging", "prod"])
def test_routes_do_not_depend_on_the_environment(environment):
    script = ("from app.main import app; from fastapi.routing import iter_route_contexts; "
              "print(sorted((c.path, sorted(c.methods or [])) for c in iter_route_contexts(app.routes)))")
    env = {**os.environ, "ALLOWED_HOSTS": "app.example.org"}  # required outside dev
    out = [subprocess.run([sys.executable, "-c", script], env={**env, "APP_ENV": e}, capture_output=True,
                          text=True, check=True).stdout for e in ("dev", environment)]
    assert out[0] == out[1]
