"""Getting a hash from DOJ. Nothing here contacts DOJ: the name is pointed at a local server."""

import hashlib
import http.client
import http.server
import socket
import ssl
import threading
import time

import pytest

from corroborate import doj, fetch

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"
PDF = b"%PDF-1.4 not really"
HASH = hashlib.sha256(PDF).hexdigest()
NUMBER = "EFTA00000333"
PATH = "/epstein/files/DataSet%201/EFTA00000333.pdf"


class Doj(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, dict(self.headers), time.monotonic()))
        self.server.before()
        status, headers, body = self.server.answer
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


def pdf(body=PDF, length=None, kind="application/pdf", status=200):
    return status, {"Content-Type": kind, "Content-Length": str(length or len(body))}, body


@pytest.fixture
def server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Doj)
    server.requests, server.answer, server.before = [], pdf(), lambda: None
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def lookups(server):
    """Every name the process looks up. DOJ's leads to the local server, others nowhere."""
    names, real = [], socket.getaddrinfo

    def lookup(host, port, *args, **kwargs):
        names.append((host, port))
        if host != "www.justice.gov":
            raise OSError("no such host in this test")
        return real("127.0.0.1", server.server_port, *args, **kwargs)

    # A patch of its own: a test that undoes its patches must never open the way to DOJ.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket, "getaddrinfo", lookup)
        yield names


def plain():
    """The real connection without TLS, which the local server does not speak."""
    return http.client.HTTPConnection(doj.HOST, timeout=10)


def test_a_proxy_is_ignored_and_tls_is_verified(lookups, monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://proxy.example:3128")
    # The real connection: the local server cannot do TLS, so there is no hash.
    with pytest.raises(fetch.Failed):
        fetch.download_hash(333)
    assert lookups == [("www.justice.gov", 443)]
    context = fetch.connect()._context
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
