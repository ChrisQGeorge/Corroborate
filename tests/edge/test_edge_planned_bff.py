"""PLANNED edge checks for BFF sessions (ADR-0010, docs/design/04 §3.3, §6 items 5). Marked `edge` + `planned`.

All need a LIVE session (EDGE_SESSION_COOKIE="name=value"); without one they skip (skip beats xfail). They are
strict xfails: they flip red the day the behaviour lands, and then the marker must be removed.
"""
import os

import pytest

pytestmark = [pytest.mark.edge, pytest.mark.planned,
              pytest.mark.skipif(not os.environ.get("EDGE_SESSION_COOKIE"), reason="no EDGE_SESSION_COOKIE")]


def _cookie():
    name, _, value = os.environ["EDGE_SESSION_COOKIE"].partition("=")
    return name, value


@pytest.mark.xfail(strict=True, reason="PLANNED: docs/design/04-security-and-threat-model.md §3.3 session cookie is named __Host-corroborate_session (oauth2-proxy.cfg currently sets __Host-corroborate)")
def test_session_cookie_name():
    assert _cookie()[0] == "__Host-corroborate_session"


@pytest.mark.xfail(strict=True, reason="PLANNED: docs/design/04-security-and-threat-model.md §6.5 logout invalidates the server session (replaying the cookie -> 401)")
def test_logout_invalidates_server_session(client):
    name, value = _cookie()
    assert client.get("/api/me", cookies={name: value}).status_code == 200
    client.get("/oauth2/sign_out", cookies={name: value})
    assert client.get("/api/me", cookies={name: value}).status_code == 401


@pytest.mark.xfail(strict=True, reason="PLANNED: docs/adr/0010-bff-sessions.md + NFR-2: the browser never sees an access, refresh or ID token (no JWT in any response)")
def test_no_jwt_reaches_the_browser(client):
    import re
    name, value = _cookie()
    r = client.get("/api/me", cookies={name: value})
    jwt = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.")
    assert not jwt.search(r.text) and not any(jwt.search(v) for v in r.headers.values())
    assert not jwt.search(value)  # the cookie is an opaque ticket, not a token
