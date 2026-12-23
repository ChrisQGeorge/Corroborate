"""Rate limits, size limits, timeouts and client addresses at the public edge, with the shipped limit values.

Clients with their own addresses are containers attached to the instance's `edge` network. Use a dedicated instance:
the tests exhaust limits on purpose.
"""
import json
import secrets
import socket
import ssl
import subprocess
import time

import pytest

from stacklib import clean_env, docker, render

CLIENT_IMAGE = "python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7"
REALM = "/auth/realms/corroborate"
FORM = "application/x-www-form-urlencoded"

# Runs inside a client container: reads a list of actions on stdin, prints one JSON result per action.
AGENT = r'''
import http.client, json, re, socket, ssl, sys
from html import unescape
from urllib.parse import urlencode, urljoin, urlsplit
edge, host, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
ctx = ssl.create_default_context(cafile="/ca.crt")
jar = {}

class Conn(http.client.HTTPSConnection):
    def connect(self):
        self.sock = ctx.wrap_socket(socket.create_connection((edge, port), 20), server_hostname=host)

conn = Conn(host, port, context=ctx)  # kept alive: a burst must arrive faster than the limit refills

def req(method, target, body=None, headers=None):
    h = {"Host": f"{host}:{port}", **(headers or {})}
    if jar:
        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in jar.items())
    conn.request(method, target, body, h)
    r = conn.getresponse()
    data = r.read().decode("utf-8", "replace")
    for v in r.msg.get_all("Set-Cookie") or []:
        name, _, value = v.split(";")[0].partition("=")
        jar[name] = value
    return r, data

def failed_login(user):
    jar.clear()
    target = "/oauth2/start?rd=/"
    for _ in range(5):
        r, data = req("GET", target)
        if r.status not in (302, 303):
            break
        u = urlsplit(urljoin(f"https://{host}:{port}{target}", r.getheader("Location")))
        target = u.path + "?" + u.query
    action = urlsplit(unescape(re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', data).group(1)))
    r, data = req("POST", action.path + "?" + action.query, urlencode({"username": user, "password": "wrong-pass"}),
                  {"Content-Type": "application/x-www-form-urlencoded"})
    return {"status": r.status}

for action in json.load(sys.stdin):
    if action[0] == "failed_login":
        out = failed_login(action[1])
    else:
        _, method, target, count, headers = action
        statuses, retry = [], None
        for i in range(count):
            h = {k: v.replace("{i}", str(i % 250)) for k, v in headers.items()}
            r, _ = req(method, target, "" if method == "POST" else None, h)
            statuses.append(r.status)
            retry = r.getheader("Retry-After") or retry
        out = {"statuses": statuses, "retry_after": retry}
    print(json.dumps(out), flush=True)
'''


class Client:
    """One container on the edge network, kept running so that it keeps its address."""

    def __init__(self, stack, name):
        self.stack = stack
        network = render(stack)["networks"]["edge"]["name"]
        caddy = stack.compose("ps", "-q", "caddy").stdout.strip()
        info = json.loads(docker("inspect", caddy).stdout)[0]
        self.edge_ip = info["NetworkSettings"]["Networks"][network]["IPAddress"]
        self.id = docker("run", "-d", "--rm", "--name", f"{stack.name}-{name}", "--network", network,
                         "--label", f"com.docker.compose.project={stack.name}", "-v", f"{stack.ca}:/ca.crt:ro",
                         "--cap-drop", "ALL", CLIENT_IMAGE, "sleep", "900").stdout.strip()
        self.ip = json.loads(docker("inspect", self.id).stdout)[0]["NetworkSettings"]["Networks"][network]["IPAddress"]

    def run(self, *actions):
        p = subprocess.run(["docker", "exec", "-i", self.id, "python", "-c", AGENT, self.edge_ip, self.stack.host,
                            str(self.stack.port)], input=json.dumps(actions), capture_output=True, text=True,
                           timeout=300, env=clean_env())
        assert p.returncode == 0, p.stderr
        return [json.loads(line) for line in p.stdout.splitlines()]

    def burst(self, method, target, count, headers=None):
        return self.run(["burst", method, target, count, headers or {}])[0]

    def close(self):
        docker("rm", "-f", self.id, check=False)


@pytest.fixture(scope="module")
def clients(stack):
    made = [Client(stack, "client-a"), Client(stack, "client-b")]
    yield made
    for client in made:
        client.close()


LOGIN_POST = f"{REALM}/login-actions/authenticate"


def test_a_normal_login_stays_within_the_limits(stack):
    seeded = stack.run_script("tests/scripts/seed-test-user.sh", capture_output=True, text=True, timeout=300)
    assert seeded.returncode == 0, seeded.stderr
    smoke = stack.run_script("tests/scripts/smoke-login.sh", capture_output=True, text=True, timeout=300)
    assert smoke.returncode == 0, smoke.stdout[-3000:]


def test_one_address_exhausting_login_does_not_limit_another(stack, kcadm, clients):
    a, b = clients
    assert a.ip != b.ip
    first = a.burst("POST", LOGIN_POST, 16)
    assert 429 in first["statuses"] and first["statuses"][0] != 429, first
    assert first["retry_after"] == "60"
    # B, at the same moment, sends the very same request and is not limited.
    assert b.burst("POST", LOGIN_POST, 1)["statuses"] != [429]
    # B, at the same moment: a full failed login, and Keycloak records B's own address.
    user = f"nobody-{secrets.token_hex(4)}"
    assert b.run(["failed_login", user])[0]["status"] == 200
    events = kcadm.json("get", "events", "-r", "corroborate", "-q", "type=LOGIN_ERROR")
    assert [e["ipAddress"] for e in events if e.get("details", {}).get("username") == user] == [b.ip]
    log = stack.compose("logs", "--no-color", "ratelimit").stdout
    assert f"client: {a.ip}" in log and f"client: {b.ip}" not in log
    assert "session_code" not in log and "referrer" not in log


def test_forged_address_headers_do_not_help(clients):
    a, _ = clients
    forged = {"X-Forwarded-For": "203.0.113.{i}", "X-Real-Ip": "198.51.100.{i}", "Forwarded": "for=192.0.2.{i}"}
    statuses = a.burst("POST", LOGIN_POST, 8, forged)["statuses"]
    assert statuses.count(429) >= 6, statuses


@pytest.mark.parametrize("method,target,burst", [
    ("POST", f"{REALM}/login-actions/registration", 5),
    ("POST", f"{REALM}/login-actions/reset-credentials", 5),
    ("GET", "/oauth2/start?rd=/", 20),
    ("GET", "/api/me", 40),
    ("GET", f"{REALM}/.well-known/openid-configuration", 100),
])
def test_each_class_is_limited_past_its_burst(clients, method, target, burst):
    _, b = clients
    time.sleep(1)
    statuses = b.burst(method, target, 3 * burst)["statuses"]
    assert 429 not in statuses[:burst], statuses
    assert 429 in statuses, statuses


def test_variant_spellings_of_the_api_path_are_counted(clients):
    a, _ = clients
    for target in ("/API/me", "//api/me", "/%61pi/me"):
        time.sleep(5)
        assert 429 in a.burst("GET", target, 120)["statuses"], target


def test_a_limit_recovers(clients):
    a, _ = clients
    assert 429 in a.burst("GET", "/api/me", 120)["statuses"]
    time.sleep(3)
    assert a.burst("GET", "/api/me", 5)["statuses"] == [401] * 5


def request(stack, head: bytes, body: bytes = b"") -> bytes:
    ctx = ssl.create_default_context(cafile=str(stack.ca))
    with ctx.wrap_socket(socket.create_connection((stack.resolve_ip, stack.port), timeout=30),
                         server_hostname=stack.host) as sock:
        sock.sendall(head)
        try:
            sock.sendall(body)
        except OSError:
            pass  # the server may refuse before reading everything
        reply = b""
        try:
            while part := sock.recv(4096):
                reply += part
        except OSError:
            pass
        return reply


def head(stack, path, extra):
    return (f"POST {path} HTTP/1.1\r\nHost: {stack.host}:{stack.port}\r\nContent-Type: {FORM}\r\n"
            f"Connection: close\r\n{extra}\r\n\r\n").encode()


@pytest.mark.parametrize("chunked", [False, True], ids=["content-length", "chunked"])
def test_oversized_body_is_refused(stack, chunked):
    body = b"a=" + b"x" * (2 * 1024 * 1024)
    if chunked:
        data = b"%x\r\n%s\r\n0\r\n\r\n" % (len(body), body)
        reply = request(stack, head(stack, f"{REALM}/protocol/openid-connect/token", "Transfer-Encoding: chunked"), data)
    else:
        reply = request(stack, head(stack, f"{REALM}/protocol/openid-connect/token", f"Content-Length: {len(body)}"), body)
    assert reply.startswith(b"HTTP/1.1 413"), reply
    assert reply.endswith(b"\r\n\r\n"), "the body reached Keycloak (it wrote an error page): the edge did not refuse it"


def test_post_bodies_still_reach_the_upstream(stack):
    body = b"grant_type=password&client_id=no-such-client"
    time.sleep(4)
    reply = request(stack, head(stack, f"{REALM}/protocol/openid-connect/token", f"Content-Length: {len(body)}"), body)
    assert reply.startswith(b"HTTP/1.1 401"), reply  # Keycloak read client_id from the body


def test_slow_request_headers_are_cut_off(stack):
    ctx = ssl.create_default_context(cafile=str(stack.ca))
    with ctx.wrap_socket(socket.create_connection((stack.resolve_ip, stack.port), timeout=30),
                         server_hostname=stack.host) as sock:
        start = time.monotonic()
        sock.sendall(b"GET / HTTP/1.1\r\n")
        try:
            while sock.recv(200):
                pass
        except TimeoutError:
            pytest.fail("the connection stayed open")
        except OSError:
            pass
    assert time.monotonic() - start < 15


def test_login_is_not_served_without_the_limiter(stack):
    """Runs last."""
    stack.compose("stop", "ratelimit")
    try:
        for path in (f"{REALM}/.well-known/openid-configuration", "/api/me", "/oauth2/start"):
            reply = request(stack, (f"GET {path} HTTP/1.1\r\nHost: {stack.host}:{stack.port}\r\n"
                                    "Connection: close\r\n\r\n").encode())
            assert reply.startswith(b"HTTP/1.1 502"), (path, reply)
    finally:
        stack.compose("up", "-d", "--wait", "ratelimit")
