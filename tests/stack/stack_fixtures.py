"""Pytest fixtures for live tests against one isolated instance.

Enable from a conftest.py outside tests/stack with:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stack"))
    from stack_fixtures import *  # noqa: F401,F403
STACK_ENV names the env file of a running instance (tests/stack/run-live.sh sets it). Without it the tests are
skipped, or fail when STACK_REQUIRED=1.
"""
import os
import socket
import ssl

import pytest

from stacklib import Kcadm, Mailpit, Stack

__all__ = ["stack", "stack_url", "stack_ca", "kcadm", "mailpit", "stack_exec", "edge_client_factory", "edge_client"]


@pytest.fixture(scope="session")
def stack():
    env_file = os.environ.get("STACK_ENV")
    if not env_file:
        msg = "STACK_ENV is not set; run through tests/stack/run-live.sh"
        if os.environ.get("STACK_REQUIRED") == "1":
            pytest.fail(msg)
        pytest.skip(msg)
    return Stack(env_file)


@pytest.fixture(scope="session")
def stack_url(stack):
    return stack.url


@pytest.fixture(scope="session")
def stack_ca(stack):
    return stack.ca


@pytest.fixture(scope="session")
def kcadm(stack):
    k = Kcadm(stack)
    yield k
    k.close()


@pytest.fixture(scope="session")
def mailpit(stack):
    return Mailpit(stack.mailpit_url)


@pytest.fixture(scope="session")
def stack_exec(stack):
    """stack_exec(service, *cmd, input=None, check=True, user=None) -> CompletedProcess"""
    return stack.exec


@pytest.fixture(scope="session")
def edge_client_factory(stack):
    """Returns new httpx clients (separate cookie jars) for the instance. TLS is verified against its CA."""
    import httpx

    real = socket.getaddrinfo

    def patched(host, *a, **k):  # map the public name at the socket layer only; TLS still checks the name
        return real(stack.resolve_ip if host == stack.host else host, *a, **k)

    socket.getaddrinfo = patched
    made = []

    def make(**kw):
        kw.setdefault("follow_redirects", False)
        kw.setdefault("timeout", 20)
        client = httpx.Client(base_url=stack.url, verify=ssl.create_default_context(cafile=str(stack.ca)),
                              trust_env=False, **kw)
        made.append(client)
        return client

    yield make
    for client in made:
        client.close()
    socket.getaddrinfo = real


@pytest.fixture
def edge_client(edge_client_factory):
    return edge_client_factory()
