"""The role x endpoint table. A new route needs a row here, and each row names every role.

`expect` is the status each role receives for an otherwise valid request. Roles do not exist in the api yet: apart from
`anonymous`, the columns differ only in the account id sent, and the live suite creates only the roles that can exist.
A "check" row also needs a fake authorisation client in test_access_matrix.py; until there is one the case fails.
"""
import uuid
from dataclasses import dataclass

ROLES = ("anonymous", "user", "blocked", "catalog_reviewer", "graph_reviewer", "scope_reviewer", "moderator", "admin")


@dataclass(frozen=True)
class Rule:
    rule: str  # "public" | "authenticated" | "check", as declared on the route (app.access)
    expect: dict[str, int]
    reason: str = ""  # required for "public"
    relation: str | None = None
    object_kind: str | None = None


def everyone(status: int) -> dict[str, int]:
    return dict.fromkeys(ROLES, status)


ACCESS: dict[tuple[str, str], Rule] = {
    ("GET", "/healthz"): Rule(
        "public", everyone(200),
        reason="container liveness probe; Caddy forwards only /api/*, so it is unreachable from the edge and returns a constant"),
    ("GET", "/api/me"): Rule("authenticated", {**everyone(200), "anonymous": 401}),
}


def identity_for(role: str) -> dict[str, str]:
    """The headers the edge would set for an account of this role."""
    if role not in ROLES:
        raise ValueError(role)
    if role == "anonymous":
        return {}
    return {
        "X-Auth-Request-User": str(uuid.uuid5(uuid.NAMESPACE_URL, f"test-account:{role}")),
        "X-Auth-Request-Preferred-Username": role,
        "X-Auth-Request-Email": f"{role}@corroborate.test",
    }
