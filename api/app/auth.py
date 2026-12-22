"""Identity from the oauth2-proxy hop.

TRUST BOUNDARY: the api is never published. The only route to it is Caddy, which (1) strips every
client-supplied X-Auth-Request-* / X-Forwarded-* header, (2) runs forward_auth against oauth2-proxy,
and (3) copies ONLY X-Auth-Request-User/-Email from oauth2-proxy's reply onto the proxied request.
So a header that reaches us was set by oauth2-proxy or not at all. We deliberately add no shared
secret on top (keep it simple); tests/edge/test_edge_spoof.py proves the public edge drops spoofed values.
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
