"""ADR-0010 (BFF sessions: oauth2-proxy + Valkey) + design 04 §3.3. The session itself lives in oauth2-proxy, so the
bulk of this behaviour is asserted at the EDGE (tests/edge/test_edge_planned_bff.py). Here: the api-side parts.
Proposed seam: app.sessions."""
import pytest
from planned_helpers import mark, module, need


class FakeValkey:
    def __init__(self, keys):
        self.keys = dict(keys)

    def scan_keys_for_sub(self, sub):
        return [k for k, v in self.keys.items() if v == sub]

    def delete(self, *keys):
        for k in keys:
            self.keys.pop(k, None)


class FakeKeycloak:
    def __init__(self):
        self.revoked = []

    def revoke_user_sessions(self, sub):
        self.revoked.append(sub)


@mark("docs/design/04-security-and-threat-model.md §3.3: 'log out everywhere' = Keycloak user-session revocation + Valkey purge for that sub")
def test_logout_everywhere_revokes_both_stores():
    logout_everywhere = need("sessions", "logout_everywhere")
    vk = FakeValkey({"sess:1": "sub-a", "sess:2": "sub-a", "sess:3": "sub-b"})
    kc = FakeKeycloak()
    logout_everywhere("sub-a", valkey=vk, keycloak=kc)
    assert kc.revoked == ["sub-a"]
    assert set(vk.keys) == {"sess:3"}


@mark("docs/design/04-security-and-threat-model.md §3.3: route POST /api/me/logout-everywhere requires an identity and the CSRF gate")
def test_logout_everywhere_route_requires_identity():
    from app.main import app
    from starlette.testclient import TestClient
    c = TestClient(app, base_url="http://corroborate.test")
    assert c.post("/api/me/logout-everywhere").status_code == 401  # exists (not 404/405) and is protected
    assert c.post("/api/me/logout-everywhere", headers={"X-Auth-Request-User": "11111111-1111-4111-8111-111111111111"}).status_code in (200, 204)


@mark("docs/design/06-operations.md §7: session-wide logout = rotate cookie_secret + flush Valkey + revoke Keycloak sessions")
def test_session_wide_logout_procedure_steps():
    plan = need("sessions", "session_wide_logout_plan")
    assert [s["action"] for s in plan()] == ["rotate_cookie_secret", "flush_valkey_sessions", "revoke_keycloak_sessions"]


@mark("docs/adr/0010-bff-sessions.md: the api never mints, stores or validates tokens/sessions (no custom session code)")
def test_api_has_no_session_module_surface():
    sessions = module("sessions")
    for forbidden in ("create_session", "issue_token", "decode_jwt", "verify_jwt", "login"):
        assert not hasattr(sessions, forbidden)
