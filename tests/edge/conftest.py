"""Shared edge client. See test_edge_spoof.py docstring for the env vars."""
import os
import socket
from urllib.parse import urlparse

import httpx
import pytest

EDGE_URL = os.environ.get("EDGE_URL", "https://corroborate.test:8443")
RESOLVE_IP = os.environ.get("EDGE_RESOLVE_IP", "127.0.0.1")
CA = os.environ.get("EDGE_CA", "")
REQUIRED = os.environ.get("EDGE_REQUIRED") == "1"


@pytest.fixture(scope="module")
def client():
    u = urlparse(EDGE_URL)
    port = u.port or 443
    try:
        socket.create_connection((RESOLVE_IP, port), timeout=3).close()
    except OSError as e:
        msg = f"edge unreachable at {RESOLVE_IP}:{port}: {e}"
        if REQUIRED:
            pytest.fail(msg)
        pytest.skip(msg)
    verify = CA if CA else True
    # Route the public hostname to RESOLVE_IP at the socket layer; TLS verifies against the real name.
    real = socket.getaddrinfo
    def patched(host, *a, **k):
        return real(RESOLVE_IP if host == u.hostname else host, *a, **k)
    socket.getaddrinfo = patched
    with httpx.Client(base_url=EDGE_URL, verify=verify, follow_redirects=False, timeout=10) as c:
        yield c
    socket.getaddrinfo = real
