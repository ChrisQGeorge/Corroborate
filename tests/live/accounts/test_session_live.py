"""Session cookies, session identifiers, logout and refresh-token reuse."""
import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit

from flows import REALM, app_login, app_login_page, authorize, go, me, signed_in

PROXY = "__Host-corroborate"


def issued(client) -> list:
    """Every Set-Cookie header the client receives from now on."""
    seen = []
    client.event_hooks["response"].append(lambda r: seen.extend(r.headers.get_list("set-cookie")))
    return seen


def cookie_header(headers, name) -> str:
    found = [h for h in headers if h.startswith(f"{name}=") and h.split(";")[0].split("=", 1)[1].strip('"')]
    assert found, f"no {name} cookie was set"
    return found[-1]


def jar(client) -> dict:
    return {c.name: c.value for c in client.cookies.jar}


def test_session_cookie_flags(browser, accounts):
    user = accounts.create()
    client = browser()
    seen = issued(client)
    signed_in(client, user["name"], user["password"])
    header = cookie_header(seen, PROXY)
    parts = [p.strip().lower() for p in header.split(";")[1:]]
    assert PROXY.startswith("__Host-")
    assert {"secure", "httponly", "samesite=lax", "path=/"} <= set(parts), parts
    assert not any(p.startswith("domain=") for p in parts), parts


def planted_login(browser, accounts) -> tuple:
    """One client opens the login page; a second client starts with those cookies and a planted proxy cookie, and
    logs in. Returns (first client, its form action, its cookies before the login, the second client)."""
    user = accounts.create()
    first = browser()
    action = app_login_page(first).form("kc-form-login")
    assert action
    before = jar(first)
    assert any(n.startswith("AUTH_SESSION_ID") for n in before), sorted(before)
    second = browser()
    for c in first.cookies.jar:
        second.cookies.jar.set_cookie(c)
    second.cookies.set(PROXY, "planted-value", domain=second.base_url.host, path="/")
    signed_in(second, user["name"], user["password"])
    return first, action, before, second


def test_cookies_from_before_the_login_give_no_session(browser, accounts):
    first, action, before, second = planted_login(browser, accounts)
    after = {c.name: c.value for c in second.cookies.jar if c.value != "planted-value"}
    assert after.get(PROXY), "the planted proxy value was kept"
    assert "KEYCLOAK_IDENTITY" in after and "KEYCLOAK_IDENTITY" not in before
    for client in (first, browser()):
        if client is not first:
            for name, value in before.items():
                client.cookies.set(name, value, domain=client.base_url.host, path=f"/auth/realms/{REALM}/")
        assert me(client) == 401
        page, _ = authorize(client)
        assert "code=" not in page.url and page.form("kc-form-login"), "the earlier cookies reach a signed-in session"
    go(first, action)  # the login form opened before the login
    assert me(first) == 401
    planted = browser()
    planted.cookies.set(PROXY, "planted-value", domain=planted.base_url.host, path="/")
    assert me(planted) == 401


def test_replayed_cookie_dead_after_logout(browser, accounts):
    user = accounts.create()
    client = signed_in(browser(), user["name"], user["password"])
    stolen = client.cookies.get(PROXY)
    replay = browser()
    assert replay.get("/api/me", headers={"Cookie": f"{PROXY}={stolen}"}).status_code == 200, "control case"
    client.get("/oauth2/sign_out?rd=/")
    assert browser().get("/api/me", headers={"Cookie": f"{PROXY}={stolen}"}).status_code == 401
    assert accounts.sessions(user["id"]) == [], "the Keycloak session survived the logout"


def test_refresh_reuse_revokes(stack, browser, accounts):
    user = accounts.create()
    client = browser()
    app_login(client, user["name"], user["password"])
    assert me(client) == 200
    redirect = f"{str(client.base_url).rstrip('/')}/oauth2/callback"
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = urlencode({"client_id": "corroborate-web", "redirect_uri": redirect, "response_type": "code",
                       "scope": "openid", "code_challenge": challenge, "code_challenge_method": "S256"})
    page = go(client, f"/auth/realms/{REALM}/protocol/openid-connect/auth?{query}", stop_at=redirect)
    code = parse_qs(urlsplit(page.url).query).get("code")
    assert code, "no authorization code"
    secret = (stack.dir / "secrets" / "oauth2_proxy_client_secret").read_text()
    token_url = f"/auth/realms/{REALM}/protocol/openid-connect/token"

    def token(**data):
        return client.post(token_url, data={"client_id": "corroborate-web", "client_secret": secret, **data})

    first = token(grant_type="authorization_code", code=code[0], redirect_uri=redirect, code_verifier=verifier)
    assert first.status_code == 200, first.status_code
    old = first.json()["refresh_token"]
    second = token(grant_type="refresh_token", refresh_token=old)
    assert second.status_code == 200, "control case: the first refresh"
    newest = second.json()["refresh_token"]
    reused = token(grant_type="refresh_token", refresh_token=old)
    assert (reused.status_code, reused.json().get("error")) == (400, "invalid_grant"), "a used token was accepted"
    after = token(grant_type="refresh_token", refresh_token=newest)
    assert (after.status_code, after.json().get("error")) == (400, "invalid_grant"), "the newest token survived"
