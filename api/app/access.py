"""Declared access rule of each API route.

Every route names who may call it. The declaration does not enforce anything by itself: enforcement is the route's
dependencies (`current_user` today). tests/api/test_access_matrix.py fails when a route has no declaration, when the
declaration and the dependencies disagree, or when the route has no row in the role table (tests/api/access_matrix.py).
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypeVar

F = TypeVar("F", bound=Callable[..., object])
ATTRIBUTE = "__access__"


@dataclass(frozen=True)
class Access:
    rule: Literal["public", "authenticated", "check"]
    relation: str | None = None  # "check" only: the authorisation relation to test
    object_kind: str | None = None  # "check" only: the kind of object it is tested on

    def __post_init__(self) -> None:
        if self.rule not in ("public", "authenticated", "check"):
            raise ValueError(f"unknown access rule {self.rule!r}")
        if (self.rule == "check") != bool(self.relation and self.object_kind):
            raise ValueError("relation and object_kind are required for 'check' and only for it")


PUBLIC = Access("public")
AUTHENTICATED = Access("authenticated")


def declare(access: Access) -> Callable[[F], F]:
    """Place below the route decorator: `@app.get(...)` then `@declare(AUTHENTICATED)`."""
    def mark(endpoint: F) -> F:
        setattr(endpoint, ATTRIBUTE, access)
        return endpoint
    return mark
