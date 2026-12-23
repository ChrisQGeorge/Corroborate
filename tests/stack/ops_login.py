"""Authorization-code login to the admin console through the operator listener (stdlib only).

Drives the pages the way a browser does: follows redirects (all must stay on the listener), posts the login form,
enrols or presents a TOTP code, and exchanges the authorization code for a token.
"""
import base64
import hashlib
import hmac
import http.client
import json
import re
import secrets
import struct
import time
from html import unescape
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def totp(secret: str, at: float = None) -> str:
    """RFC 6238 with Keycloak's defaults (SHA-1, 30 s, 6 digits); the key is the raw secret string."""
    counter = struct.pack(">Q", int((time.time() if at is None else at) // 30))
    digest = hmac.new(secret.encode(), counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    return f"{(struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 10**6:06d}"


class Page:
    def __init__(self, status, url, body):
        self.status, self.url, self.body = status, url, body

    def action(self, form_id: str):
        for tag in re.findall(r"<form\b[^>]*>", self.body):
            if f'id="{form_id}"' in tag:
                return urljoin(self.url, unescape(re.search(r'action="([^"]+)"', tag).group(1)))
        return None

    def hidden(self, name: str):
        for tag in re.findall(r"<input\b[^>]*>", self.body):
            if f'name="{name}"' in tag:
                value = re.search(r'value="([^"]*)"', tag)
                return unescape(value.group(1)) if value else None
        return None


class Console:
    """One browser session against http://localhost:<port>."""

    def __init__(self, port: int, realm: str = "master"):
        self.origin = f"http://localhost:{port}"
        self.port = port
        self.realm = realm
        self.cookies = {}
        self.visited = []
        self.verifier = secrets.token_urlsafe(48)
        self.redirect_uri = f"{self.origin}/auth/admin/{realm}/console/"

    def request(self, method: str, url: str, body: str = None, headers: dict = None) -> Page:
        """Follows redirects, stopping at the console's redirect URI (the page holding the authorization code)."""
        for _ in range(12):
            u = urlsplit(url)
            assert f"{u.scheme}://{u.netloc}" == self.origin, f"left the operator listener: {url.split('?')[0]}"
            self.visited.append(url)
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
            h = {"Host": u.netloc, **(headers or {})}
            if self.cookies:
                h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
            conn.request(method, u.path + (f"?{u.query}" if u.query else ""), body, h)
            r = conn.getresponse()
            data = r.read().decode("utf-8", "replace")
            for cookie in r.msg.get_all("Set-Cookie") or []:
                name, _, value = cookie.split(";")[0].partition("=")
                if value.strip('"'):
                    self.cookies[name] = value
                else:
                    self.cookies.pop(name, None)
            location = r.getheader("Location")
            conn.close()
            if r.status not in (301, 302, 303, 307, 308):
                return Page(r.status, url, data)
            url, method, body, headers = urljoin(url, location), "GET", None, None
            if url.startswith(self.redirect_uri):
                return Page(r.status, url, "")
        raise AssertionError("too many redirects")

    def start(self) -> Page:
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip("=")
        query = urlencode({"client_id": "security-admin-console", "redirect_uri": self.redirect_uri,
                           "response_type": "code", "scope": "openid", "code_challenge": challenge,
                           "code_challenge_method": "S256"})
        return self.request("GET", f"{self.origin}/auth/realms/{self.realm}/protocol/openid-connect/auth?{query}")

    def password(self, user: str, password: str) -> Page:
        page = self.start()
        action = page.action("kc-form-login")
        assert action, f"no login form ({page.status})"
        return self.request("POST", action, urlencode({"username": user, "password": password}), FORM)

    def enrol_totp(self, page: Page) -> tuple:
        """Returns (next page, shared secret)."""
        secret = page.hidden("totpSecret")
        action = page.action("kc-totp-settings-form")
        assert secret and action, "no TOTP enrolment form"
        body = urlencode({"totp": totp(secret), "totpSecret": secret, "userLabel": "test"})
        return self.request("POST", action, body, FORM), secret

    def code(self, page: Page):
        if not page.url.startswith(self.redirect_uri):
            return None
        u = urlsplit(page.url)
        return (parse_qs(u.query) or parse_qs(u.fragment)).get("code", [None])[0]

    def token(self, page: Page) -> str:
        code = self.code(page)
        assert code, "no authorization code"
        result = self.request("POST", f"{self.origin}/auth/realms/{self.realm}/protocol/openid-connect/token",
                              urlencode({"grant_type": "authorization_code", "client_id": "security-admin-console",
                                         "code": code, "redirect_uri": self.redirect_uri,
                                         "code_verifier": self.verifier}), FORM)
        assert result.status == 200, (result.status, result.body[:200])
        return json.loads(result.body)["access_token"]
