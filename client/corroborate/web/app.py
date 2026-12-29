"""Builds the web application: protections, static files, pages and error pages."""

import mimetypes
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartParser

from corroborate import store
from corroborate.web import documents, inquiries, security, views
from corroborate.web.common import render

# FastAPI can export telemetry, and an environment variable can switch that on.
# This app sends nothing anywhere, so all of it is off.
NO_TELEMETRY = dict.fromkeys(
    ("tracing", "metrics", "logs", "operation_spans", "auto_configure"), False
)

# Keep uploads in memory: past 1 MiB, Starlette would write them to a temporary file.
MultiPartParser.spool_max_size = security.MAX_BODY_BYTES

# Some Windows registries call .css plain text, and with nosniff the browser then ignores it.
mimetypes.add_type("text/css", ".css")


def create_app(root: Path, port: int) -> FastAPI:
    app = FastAPI(
        # The built-in API pages load scripts from other sites.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(security.require_token)],
        telemetry=NO_TELEMETRY,
    )
    app.state.root = root
    app.state.port = port
    app.state.token = secrets.token_urlsafe(32)  # new at every launch
    app.state.pending_import = None
    security.install(app)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"))
    routers = [documents.router, inquiries.router, views.router]
    for router in routers:
        app.include_router(router)
    app.state.routes = {route.path for router in routers for route in router.routes}

    def error_page(request: Request, status: int, message: str) -> Response:
        return render(request, "error.html", status, message=message)

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        return error_page(request, error.status_code, error.detail)

    @app.exception_handler(store.StoreError)
    async def store_error(request, error):
        return error_page(request, 409 if isinstance(error, store.StaleError) else 400, str(error))

    @app.exception_handler(ValidationError)
    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, error):
        faults = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
        return error_page(request, 400, "; ".join(faults))

    return app
