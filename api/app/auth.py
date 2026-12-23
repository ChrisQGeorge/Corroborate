"""Identity from the oauth2-proxy hop.

An account is identified by the Keycloak `sub` (a UUID), received as X-Auth-Request-User. Username and email are
display only and never select or create an identity: a deleted and re-registered username is a different account.
Stored ownership (none exists yet) must key on `sub`.

TRUST BOUNDARY: the api publishes no port and shares a network only with the edge (Caddy), which (1) strips every
client-supplied X-Auth-Request-* / X-Forwarded-* header, (2) runs forward_auth against oauth2-proxy, and (3) copies
ONLY the identity headers from oauth2-proxy's reply onto the proxied request. The api checks no shared secret, so the
boundary is that network membership, pinned by tests/config/test_compose_networks.py and
tests/stack/test_network_isolation_live.py. A process on the docker host can still reach container addresses.
tests/edge/test_edge_spoof.py checks that the public edge drops spoofed values.
"""
import uuid
from dataclasses import dataclass

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class User:
    sub: str
    username: str
    email: str


def _canonical_uuid(value: str) -> bool:
    """Lowercase 8-4-4-4-12 form only: one account has exactly one spelling."""
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def current_user(request: Request) -> User:
    values = request.headers.getlist("x-auth-request-user")
    sub = values[0].strip() if len(values) == 1 else ""
    if not _canonical_uuid(sub):
        raise HTTPException(status_code=401, detail="unauthenticated")
    username = request.headers.get("x-auth-request-preferred-username", "").strip()
    email = request.headers.get("x-auth-request-email", "").strip()
    return User(sub=sub, username=username, email=email)
