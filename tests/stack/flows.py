"""Browser-like account flows against one instance: login, registration, reset, account actions and mail links.

Every helper takes an httpx client from the `edge_client_factory` fixture, so each client is one browser with its own
cookie jar. Redirects are followed by hand so that a flow can stop at a client's redirect URI.
"""
import base64
import hashlib
import json
import re
import secrets
import time
from html import unescape
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

REALM = "corroborate"


def new_password() -> str:
    return "Pw-" + secrets.token_hex(14) + "-Zz9"


def new_name(prefix: str = "u") -> str:
    return prefix + secrets.token_hex(5)


def email_of(name: str) -> str:
    return f"{name}@corroborate.test"


class Accounts:
    """Creates users through the admin API and removes them afterwards."""

    def __init__(self, kcadm):
        self.kcadm = kcadm
        self.made = []

    def create(self, prefix: str = "u", password: str = None) -> dict:
        name, password = new_name(prefix), password or new_password()
        self.kcadm.run("create", "users", "-r", REALM, "-s", f"username={name}", "-s", f"email={email_of(name)}",
                       "-s", "emailVerified=true", "-s", "enabled=true")
        uid = self.find(name)["id"]
        self.made.append(uid)
        self.set_password(uid, password)
        return {"id": uid, "name": name, "email": email_of(name), "password": password}

    def set_password(self, uid: str, password: str, check: bool = True) -> None:
        self.kcadm.run("update", f"users/{uid}/reset-password", "-r", REALM, "-n", "-f", "-",
                       input=json.dumps({"type": "password", "temporary": False, "value": password}), check=check)

    def find(self, name: str):
        found = self.kcadm.json("get", "users", "-r", REALM, "-q", f"username={name}", "-q", "exact=true")
        return found[0] if found else None

    def representation(self, uid: str) -> dict:
        return self.kcadm.json("get", f"users/{uid}", "-r", REALM)

    def sessions(self, uid: str) -> list:
        return self.kcadm.json("get", f"users/{uid}/sessions", "-r", REALM)

    def cleanup(self) -> None:
        for uid in self.made:
            self.kcadm.run("delete", f"users/{uid}", "-r", REALM, check=False)
        self.made.clear()


class Page:
    """The end of a redirect chain: status, URL and body, or the redirect that left for `stop_at`."""

    def __init__(self, status: int, url: str, text: str):
        self.status, self.url, self.text = status, url, text

    def form(self, form_id: str):
        """The absolute action URL of the form with this id, or None."""
        for tag in re.findall(r"<form\b[^>]*>", self.text):
            if f'id="{form_id}"' in tag:
                return urljoin(self.url, unescape(re.search(r'action="([^"]+)"', tag).group(1)))
        return None

    def link(self, pattern: str):
        for href in re.findall(r'href="([^"]+)"', self.text):
            if re.search(pattern, href):
                return urljoin(self.url, unescape(href))
        return None

    def input_names(self) -> set:
        return set(re.findall(r'<(?:input|select|textarea)\b[^>]*\bname="([^"]+)"', self.text))


def go(client, url: str, data: dict = None, stop_at: str = None) -> Page:
    """GET (or POST `data` to) `url` and follow redirects; stops before requesting a URL that starts with `stop_at`."""
    url = urljoin(str(client.base_url), url)
    response = client.post(url, data=data) if data is not None else client.get(url)
    for _ in range(15):
        location = response.headers.get("location")
        if response.status_code not in (301, 302, 303, 307, 308) or not location:
            return Page(response.status_code, str(response.url), response.text)
        target = urljoin(str(response.url), location)
        if stop_at and target.startswith(stop_at):
            return Page(response.status_code, target, "")
        response = client.get(target)
    raise AssertionError("too many redirects")


def origin(client) -> str:
    return str(client.base_url).rstrip("/")


# ---- application session (through oauth2-proxy) -------------------------------------------------------------------
def app_login_page(client) -> Page:
    return go(client, "/oauth2/start?rd=/app")


def app_login(client, name: str, password: str, remember: bool = False) -> Page:
    page = app_login_page(client)
    action = page.form("kc-form-login")
    if not action:
        return page
    data = {"username": name, "password": password, "credentialId": ""}
    if remember:
        data["rememberMe"] = "on"
    return go(client, action, data)


def me(client) -> int:
    return client.get("/api/me").status_code


def signed_in(client, name: str, password: str, remember: bool = False):
    app_login(client, name, password, remember)
    assert me(client) == 200, "login did not complete"
    return client


# ---- authorization-code flow of the account console (public client, PKCE) -----------------------------------------
def account_url(client) -> str:
    return f"{origin(client)}/auth/realms/{REALM}/account/"


def authorize(client, **extra) -> tuple:
    """Returns (page, verifier). With a live single sign-on session the page URL carries `code`."""
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = {"client_id": "account-console", "redirect_uri": account_url(client), "response_type": "code",
             "scope": "openid", "code_challenge": challenge, "code_challenge_method": "S256", **extra}
    page = go(client, f"/auth/realms/{REALM}/protocol/openid-connect/auth?{urlencode(query)}",
              stop_at=account_url(client))
    return page, verifier


def account_tokens(client) -> dict:
    page, verifier = authorize(client)
    parts = urlsplit(page.url)
    code = (parse_qs(parts.query) or parse_qs(parts.fragment)).get("code")
    assert code, f"no authorization code: {page.status} {page.url.split('?')[0]}"
    response = client.post(f"/auth/realms/{REALM}/protocol/openid-connect/token", data={
        "grant_type": "authorization_code", "client_id": "account-console", "code": code[0],
        "redirect_uri": account_url(client), "code_verifier": verifier})
    assert response.status_code == 200, (response.status_code, response.text[:200])
    return response.json()


def account_api(client, token: str, method: str, path: str, **kw):
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    return client.request(method, f"/auth/realms/{REALM}/account{path}", headers=headers, **kw)


def action_page(client, action: str) -> Page:
    """Starts an application-initiated action (the account console's "change password" and similar)."""
    page, _ = authorize(client, kc_action=action)
    return page


# ---- mail ---------------------------------------------------------------------------------------------------------
def mail_to(mailpit, address: str) -> list:
    """Full messages addressed to `address`, oldest first."""
    return [mailpit.message(m["ID"]) for m in reversed(mailpit.messages(address))]


def wait_mail(mailpit, address: str, count: int = 1, timeout: float = 30) -> list:
    deadline = time.monotonic() + timeout
    while True:
        found = mail_to(mailpit, address)
        if len(found) >= count:
            return found
        assert time.monotonic() < deadline, f"{len(found)} of {count} mails to {address} within {timeout}s"
        time.sleep(0.5)


def action_link(message: dict) -> str:
    found = re.search(r'https://[^\s"<>]*action-token[^\s"<>]*', message.get("Text", ""))
    assert found, f"no action link in {message.get('Subject')!r}"
    return unescape(found.group(0)).rstrip(".")


def follow_action_link(client, link: str) -> Page:
    """Opens a mailed link, passing the "click to proceed" page where Keycloak shows one."""
    page = go(client, link)
    proceed = page.link(r"login-actions/action-token")
    return go(client, proceed) if proceed else page


# ---- registration and reset ---------------------------------------------------------------------------------------
def register(client, mailpit, name: str, extra: dict = None) -> tuple:
    """Submits the registration form and opens the verification mail. Returns (form page, page after the link)."""
    login = app_login_page(client)
    form = go(client, login.link(r"login-actions/registration"))
    action = form.form("kc-register-form")
    assert action, "no registration form"
    go(client, action, {"username": name, "email": email_of(name), **(extra or {})})
    link = action_link(wait_mail(mailpit, email_of(name))[0])
    return form, follow_action_link(client, link)


def set_password(client, page: Page, password: str) -> Page:
    action = page.form("kc-passwd-update-form")
    assert action, f"no password form: {page.status} {page.url.split('?')[0]}"
    return go(client, action, {"password-new": password, "password-confirm": password})


def request_reset(client, name: str) -> Page:
    login = app_login_page(client)
    form = go(client, login.link(r"login-actions/reset-credentials"))
    action = form.form("kc-reset-password-form")
    assert action, "no reset form"
    return go(client, action, {"username": name})
