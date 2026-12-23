"""Identity from the oauth2-proxy hop.

TRUST BOUNDARY: the api publishes no port and shares a network only with the edge (Caddy), which (1) strips every
client-supplied X-Auth-Request-* / X-Forwarded-* header, (2) runs forward_auth against oauth2-proxy, and (3) copies
ONLY the identity headers from oauth2-proxy's reply onto the proxied request. The api checks no shared secret, so the
boundary is that network membership, pinned by tests/config/test_compose_networks.py and
tests/stack/test_network_isolation_live.py. A process on the docker host can still reach container addresses.
tests/edge/test_edge_spoof.py checks that the public edge drops spoofed values.
"""
from dataclasses import dataclass

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class User:
    name: str
    email: str


def current_user(request: Request) -> User:
    name = request.headers.get("x-auth-request-user", "").strip()
    email = request.headers.get("x-auth-request-email", "").strip()
    if not name:
        raise HTTPException(status_code=401, detail="unauthenticated")
    return User(name=name, email=email)
