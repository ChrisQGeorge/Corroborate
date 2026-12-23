from fastapi import Depends, FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from .access import AUTHENTICATED, PUBLIC, declare
from .auth import User, current_user
from .config import get_settings

settings = get_settings()


class StrictHostExceptHealthz:
    """TrustedHost on every route EXCEPT exactly /healthz (the container's own localhost probe).

    /healthz is unreachable from the edge (Caddy forwards only /api/*), so the allow-list no longer
    needs localhost/127.0.0.1 entries."""

    def __init__(self, app: ASGIApp, allowed_hosts: list[str]) -> None:
        self.app = app
        self.strict = TrustedHostMiddleware(app, allowed_hosts=allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == "/healthz":
            await self.app(scope, receive, send)
        else:
            await self.strict(scope, receive, send)


# No interactive docs / schema: nothing to enumerate.
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
# empty list = every host refused (fail closed)
app.add_middleware(StrictHostExceptHealthz, allowed_hosts=settings.allowed_hosts or [])


@app.get("/healthz")
@declare(PUBLIC)
def healthz() -> dict[str, bool]:
    # Outside /api: Caddy only forwards /api/*, so this is unreachable from the edge.
    return {"ok": True}


@app.get("/api/me")
@declare(AUTHENTICATED)
def me(user: User = Depends(current_user)) -> dict[str, str]:
    return {"id": user.sub, "user": user.username, "email": user.email}
