"""ADR-0010 (BFF sessions: oauth2-proxy + Valkey) + design 04 §3.3. The session itself lives in oauth2-proxy, so the
bulk of this behaviour is asserted at the EDGE (tests/edge/test_edge_planned_bff.py) and on a live instance
(tests/stack/test_realm_sessions_live.py, "sign out all devices"). Here: the api-side parts.
Proposed seam for the operator procedure: app.sessions."""
import ast
from pathlib import Path

from planned_helpers import mark, need

import app

FORBIDDEN_NAMES = {"create_session", "issue_token", "decode_jwt", "verify_jwt", "login", "logout", "logout_everywhere"}
FORBIDDEN_IMPORTS = {"jwt", "jose", "authlib", "redis", "valkey", "itsdangerous", "keycloak"}


@mark("docs/design/06-operations.md §7: session-wide logout = rotate cookie_secret + flush Valkey + revoke Keycloak sessions")
def test_session_wide_logout_procedure_steps():
    plan = need("sessions", "session_wide_logout_plan")
    assert [s["action"] for s in plan()] == ["rotate_cookie_secret", "flush_valkey_sessions", "revoke_keycloak_sessions"]


def test_api_has_no_session_or_token_code():
    """ADR-0010: the api never mints, stores, validates or revokes tokens and sessions."""
    sources = sorted(Path(app.__file__).parent.rglob("*.py"))
    assert sources
    found = []
    for path in sources:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name in FORBIDDEN_NAMES:
                found.append(f"{path.name}: def {node.name}")
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            found += [f"{path.name}: import {n}" for n in names if n.split(".")[0] in FORBIDDEN_IMPORTS]
    assert not found, found
