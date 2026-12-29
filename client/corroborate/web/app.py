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

from corroborate import fetch, signing, store
from corroborate.web import documents, inquiries, online, reviews, security, update, views
from corroborate.web.common import own_page, render

# FastAPI can export telemetry, and an environment variable can switch that on.
# This app sends nothing anywhere, so all of it is off.
NO_TELEMETRY = dict.fromkeys(
    ("tracing", "metrics", "logs", "operation_spans", "auto_configure"), False
)

# Keep uploads in memory: past 1 MiB, Starlette would write them to a temporary file.
MultiPartParser.spool_max_size = security.MAX_BODY_BYTES

# Some Windows registries call .css plain text, and with nosniff the browser then ignores it.
mimetypes.add_type("text/css", ".css")


# What the form calls each field, for messages about what was typed.
LABELS = {
    "url": "Web address",
    "date": "Date",
    "sha256": "SHA-256",
    "sha256_date": "Day the hash was taken",
    "title": "Title",
    "question": "Question",
    "text": "Comment",
    "where": "Where",
    "start": "When (from)",
    "end": "When (to)",
}


def _error_pages(app: FastAPI) -> None:
    def show(request: Request, status: int, message: str) -> Response:
        # Reloading throws away typed text, so it is only offered when the page is out of date.
        back = own_page(request) if status == 409 else ""
        return render(request, "error.html", status, message=message, back=back)

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        return show(request, error.status_code, error.detail)

    @app.exception_handler(store.StoreError)
    async def store_error(request, error):
        return show(request, 409 if isinstance(error, store.StaleError) else 400, str(error))

    @app.exception_handler(ValidationError)
    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, error):
        return show(request, 400, "; ".join(store.explain(e, LABELS) for e in error.errors()))


def create_app(root: Path, port: int, settings: Path | None = None) -> FastAPI:
    """settings holds the answer about DOJ; without it the app never contacts anyone."""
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
    app.state.offer = None  # what the last update check found
    app.state.back_up = True  # copy the collection before an alpha is installed
    app.state.fetcher = fetch.Fetcher(root, settings)
    app.state.key = signing.default_key()  # read only when something is signed
    security.install(app)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"))
    for router in (
        documents.router,
        inquiries.router,
        reviews.router,
        views.router,
        online.router,
        update.router,
    ):
        app.include_router(router)
    _error_pages(app)
    return app
