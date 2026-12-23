#!/usr/bin/env python3
"""Headless end-to-end login smoke test against the PUBLIC edge (stdlib only).
Maps corroborate.test -> 127.0.0.1 itself and verifies TLS against ./caddy-root-ca.crt (never -k).
Env: EDGE_HOST (corroborate.test) EDGE_PORT (8443) EDGE_RESOLVE_IP (127.0.0.1) EDGE_CA (./caddy-root-ca.crt)
     MAILPIT_URL (http://127.0.0.1:8025) ; TEST_USER / TEST_USER_PASSWORD from the environment (smoke-login.sh loads .env).
     SMOKE_REGISTER=0 skips the self-registration + Mailpit verification path.
Exit 0 only if every assertion passes."""
import http.client, json, os, re, ssl, sys, time, uuid
from html import unescape
from urllib.parse import urljoin, urlsplit, urlencode

HOST = os.environ.get("EDGE_HOST", "corroborate.test")
PORT = int(os.environ.get("EDGE_PORT", "8443"))
IP = os.environ.get("EDGE_RESOLVE_IP", "127.0.0.1")
CA = os.environ.get("EDGE_CA", os.path.join(os.path.dirname(__file__), "..", "..", "caddy-root-ca.crt"))
MAILPIT = os.environ.get("MAILPIT_URL", "http://127.0.0.1:8025")
ORIGIN = f"https://{HOST}:{PORT}"
CTX = ssl.create_default_context(cafile=CA)  # verifies chain AND hostname=HOST

fails = 0
def check(ok, msg, detail=""):
    global fails
    if not ok: fails += 1
    print(("PASS" if ok else "FAIL") + ": " + msg + (f"  [{detail}]" if detail and not ok else ""), flush=True)
    return ok

class Client:
    def __init__(self): self.jar = {}; self.raw_set_cookie = []
    def _store(self, resp):
        for h in resp.msg.get_all("Set-Cookie") or []:
            self.raw_set_cookie.append(h)
            parts = [p.strip() for p in h.split(";")]
            name, _, val = parts[0].partition("=")
            attrs = {p.split("=")[0].lower(): (p.split("=", 1)[1] if "=" in p else True) for p in parts[1:]}
            if attrs.get("max-age") == "0" or val == "" or "1970" in str(attrs.get("expires", "")):
                self.jar.pop(name, None)
            else:
                self.jar[name] = val
    def req(self, method, url, body=None, headers=None, follow=False, max_redirects=15):
        for _ in range(max_redirects + 1):
            u = urlsplit(url)
            if u.scheme == "http":  # Mailpit
                conn = http.client.HTTPConnection(u.hostname, u.port, timeout=20)
            else:
                assert u.hostname == HOST, f"refusing to leave the edge: {url}"
                conn = http.client.HTTPSConnection(IP, u.port or 443, context=CTX, timeout=20)
                conn.sock = None
                conn._context = CTX
                # connect to IP but validate/SNI as HOST
                conn.connect = (lambda c=conn: _connect(c))
            h = {"Host": u.netloc, "User-Agent": "corroborate-smoke/1", "Accept": "*/*"}
            if self.jar and u.scheme == "https": h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.jar.items())
            h.update(headers or {})
            conn.request(method, (u.path or "/") + ("?" + u.query if u.query else ""), body, h)
            r = conn.getresponse(); data = r.read()
            if u.scheme == "https": self._store(r)
            conn.close()
            loc = r.getheader("Location")
            if follow and r.status in (301, 302, 303, 307, 308) and loc:
                url = urljoin(url, loc); method, body = "GET", None; continue
            r.url = url; r.body = data.decode("utf-8", "replace")
            return r
        raise RuntimeError("too many redirects")

def _connect(c):
    import socket
    sock = socket.create_connection((IP, c.port), c.timeout)
    c.sock = CTX.wrap_socket(sock, server_hostname=HOST)

def form_action(html):
    m = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', html) or re.search(r'<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"', html)
    return unescape(m.group(1)) if m else None

def is_kc_login(r): return r.status == 200 and form_action(r.body) is not None and "kc-form-login" in r.body

def login(c, user, pw, rd="/app"):
    r = c.req("GET", f"{ORIGIN}/oauth2/start?rd={rd}", follow=True)
    act = form_action(r.body)
    if not act: return r, None
    r2 = c.req("POST", urljoin(r.url, act), urlencode({"username": user, "password": pw, "credentialId": ""}).encode(),
               {"Content-Type": "application/x-www-form-urlencoded"}, follow=True)
    return r, r2

def main():
    user, pw = os.environ.get("TEST_USER"), os.environ.get("TEST_USER_PASSWORD")
    if not user or not pw: print("FAIL: TEST_USER/TEST_USER_PASSWORD not set"); return 1
    # --- unauthenticated
    c0 = Client()
    r = c0.req("GET", f"{ORIGIN}/api/me")
    check(r.status == 401, "unauthenticated GET /api/me -> 401", r.status)
    r = c0.req("GET", f"{ORIGIN}/api/me", headers={"X-Auth-Request-User": "admin", "X-Auth-Request-Email": "admin@evil.test",
               "X-Forwarded-User": "admin", "X-Forwarded-Email": "admin@evil.test", "X-Forwarded-Uri": "/oauth2/", "X-Real-Ip": "10.0.0.1"})
    check(r.status == 401 and "admin" not in r.body, "spoofed identity headers, no session -> 401", r.status)
    r = c0.req("POST", f"{ORIGIN}/api/x", b"{}", {"Content-Type": "application/json"})
    check(r.status == 403, "POST /api/x without X-Requested-With/Origin -> 403 (CSRF)", r.status)
    r = c0.req("POST", f"{ORIGIN}/api/x", b"{}", {"Content-Type": "application/json", "X-Requested-With": "x", "Origin": "https://evil.test"})
    check(r.status == 403, "POST /api/x with foreign Origin -> 403", r.status)
    r = c0.req("GET", f"{ORIGIN}/app")
    check(r.status == 200 and '<div id="root"' in r.body, "placeholder SPA HTML served at /app", r.status)
    # --- login
    c = Client()
    r1, r2 = login(c, user, pw)
    check(r1.status == 200 and form_action(r1.body) is not None, "/oauth2/start -> Keycloak login form")
    if r2 is None: return finish()
    check(urlsplit(r2.url).path == "/app" and r2.status == 200, "after login redirected back to /app", r2.url)
    me = c.req("GET", f"{ORIGIN}/api/me", headers={"X-Requested-With": "corroborate-web"})
    j = {}
    try: j = json.loads(me.body)
    except Exception: pass
    check(me.status == 200 and j.get("user") == user, "/api/me with session -> 200 and real username", f"{me.status} {me.body[:100]}")
    try: canonical = str(uuid.UUID(j.get("id", ""))) == j["id"]
    except Exception: canonical = False
    check(canonical, "/api/me id is a canonical UUID", me.body[:100])
    # spoof WITH valid session must not override
    me2 = c.req("GET", f"{ORIGIN}/api/me", headers={"X-Auth-Request-User": "admin", "X-Auth-Request-Email": "a@evil.test", "X-Forwarded-User": "admin"})
    try: j2 = json.loads(me2.body)
    except Exception: j2 = {}
    check(me2.status == 200 and j2.get("user") == user and j2.get("id") == j.get("id"), "spoofed headers WITH valid session still resolve to the real user", me2.body[:100])
    # cookie flags
    sc = [h for h in c.raw_set_cookie if h.startswith("__Host-corroborate")]
    flags = sc[-1].lower() if sc else ""
    check(bool(sc), "session cookie name starts with __Host-")
    check("secure" in flags and "httponly" in flags and "samesite=lax" in flags and "path=/" in flags and "domain=" not in flags,
          "cookie flags Secure + HttpOnly + SameSite=Lax + Path=/ + no Domain", flags[:160])
    check("access_token" not in me.body and "eyJ" not in me.body, "no token in /api/me response")
    # --- logout via the same link the SPA uses
    from urllib.parse import quote
    kc = f"{ORIGIN}/auth/realms/corroborate/protocol/openid-connect/logout?client_id=corroborate-web&post_logout_redirect_uri={quote(ORIGIN + '/', safe='')}"
    lo = c.req("GET", f"{ORIGIN}/oauth2/sign_out?rd={quote(kc, safe='')}", follow=True)
    check(lo.status in (200, 302), "logout chain completes", f"{lo.status} {lo.url}")
    post = c.req("GET", f"{ORIGIN}/api/me")
    check(post.status == 401, "after logout /api/me -> 401 (proxy session dead)", post.status)
    again = c.req("GET", f"{ORIGIN}/oauth2/start?rd=/app", follow=True)
    check(is_kc_login(again), "after logout /oauth2/start shows Keycloak login again (SSO session dead)", f"{again.status} {again.url}")
    # Also the minimal logout (rd=/) with a fresh login
    c2 = Client(); login(c2, user, pw)
    check(c2.req("GET", f"{ORIGIN}/api/me").status == 200, "second login ok")
    c2.req("GET", f"{ORIGIN}/oauth2/sign_out?rd=/", follow=True)
    check(c2.req("GET", f"{ORIGIN}/api/me").status == 401, "sign_out?rd=/ -> /api/me 401")
    check(is_kc_login(c2.req("GET", f"{ORIGIN}/oauth2/start?rd=/app", follow=True)), "sign_out?rd=/ also ended the Keycloak SSO session")
    # --- optional: self-registration + mailpit verification
    if os.environ.get("SMOKE_REGISTER", "1") != "0": register_path()
    return finish()

def register_path():
    c = Client()
    name = "smoke" + uuid.uuid4().hex[:8]; email = f"{name}@corroborate.test"; pw = "Sm0ke-" + uuid.uuid4().hex + "Zz"
    r = c.req("GET", f"{ORIGIN}/oauth2/start?rd=/app", follow=True)
    m = re.search(r'href="([^"]*registration[^"]*)"', r.body)
    if not check(bool(m), "login page offers a Register link"): return
    reg = c.req("GET", urljoin(r.url, unescape(m.group(1))), follow=True)
    fm = re.search(r'<form[^>]*action="([^"]+)"', reg.body)
    if not check(bool(fm), "registration form served"): return
    fields = {"username": name, "email": email, "firstName": "Smoke", "lastName": "Test", "password": pw, "password-confirm": pw}
    # only send fields the form actually has (the name fields exist only on a database whose realm predates the current profile)
    fields = {k: v for k, v in fields.items() if f'name="{k}"' in reg.body}
    res = c.req("POST", urljoin(reg.url, unescape(fm.group(1))), urlencode(fields).encode(), {"Content-Type": "application/x-www-form-urlencoded"}, follow=True)
    check('name="password"' not in reg.body, "registration form asks for no password before the address is verified")
    check("VERIFY_EMAIL" in res.url or "verify your email" in res.body.lower(), "registration lands on 'verify your email' (verifyEmail enforced)", res.url)
    link = None
    for _ in range(20):
        mp = Client()
        lst = json.loads(mp.req("GET", f"{MAILPIT}/api/v1/messages").body)
        for msg in lst.get("messages", []):
            if any(email == t.get("Address") for t in msg.get("To", [])):
                full = json.loads(mp.req("GET", f"{MAILPIT}/api/v1/message/{msg['ID']}").body)
                mm = re.search(re.escape(ORIGIN) + r'/auth/[^\s"<>]*action-token[^\s"<>]*', full.get("Text", "") + full.get("HTML", ""))
                if mm: link = unescape(mm.group(0)).rstrip(".")
        if link: break
        time.sleep(1)
    if not check(bool(link), "verification mail arrived in Mailpit with an action-token link"): return
    v = c.req("GET", link, follow=True)
    ok = urlsplit(v.url).path == "/app" or "verified" in v.body.lower() or v.status == 200
    check(ok, "verification link accepted", f"{v.status} {v.url}")
    # The password is set only after the address is verified.
    pm = re.search(r'<form[^>]*id="kc-passwd-update-form"[^>]*action="([^"]+)"', v.body) or re.search(r'<form[^>]*action="([^"]+)"[^>]*id="kc-passwd-update-form"', v.body)
    if not check(bool(pm), "password form follows email verification", v.url): return
    done = c.req("POST", urljoin(v.url, unescape(pm.group(1))), urlencode({"password-new": pw, "password-confirm": pw}).encode(),
                 {"Content-Type": "application/x-www-form-urlencoded"}, follow=True)
    check(urlsplit(done.url).path == "/app", "after setting the password the browser reaches /app", done.url)
    me = c.req("GET", f"{ORIGIN}/api/me")
    if me.status == 200:
        check(json.loads(me.body).get("user") == name, "freshly registered user reaches /api/me as themselves")
    else:  # some flows land back on the KC login; log in explicitly
        _, r2 = login(Client(), name, pw)
        check(r2 is not None and urlsplit(r2.url).path == "/app", "registered+verified user can log in", getattr(r2, "url", ""))

def finish():
    print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}"); return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())
