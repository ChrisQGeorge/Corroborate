"""What stops other web pages from reading or changing the collection.

Any site open in the same browser can send requests to 127.0.0.1, or point its own
domain name at it (DNS rebinding). So the Host must be exactly ours, and a change
needs our Origin and the token that is only printed into our own forms.
"""

import logging
import secrets

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response

from corroborate.model import MAX_ZIP_BYTES

MAX_BODY_BYTES = MAX_ZIP_BYTES + 100_000  # the largest upload, plus the form around it

HEADERS = {
    # Nothing loads unless listed: no script at all, and nothing from another site.
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; img-src 'self'; "
    "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # Not "no-referrer": browsers then send "Origin: null" with our own forms.
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-cache",
}


def _refusal(request: Request) -> tuple[int, str] | None:
    """Why this request must not be handled, judged from its headers alone."""
    own = f"127.0.0.1:{request.app.state.port}"
    if request.headers.getlist("host") != [own]:
        return 400, f"Open this app at http://{own}/"
    if request.method not in ("GET", "HEAD", "POST"):
        return 405, "Method not allowed"
    if request.method != "POST":
        return None
    if request.headers.getlist("origin") != [f"http://{own}"]:
        return 403, "This change did not come from this app."
    length = request.headers.get("content-length", "")
    # A chunked body has no declared size, and overrides Content-Length if both are sent.
    if "transfer-encoding" in request.headers or not (length.isascii() and length.isdigit()):
        return 411, "The request must say how long it is."
    if int(length) > MAX_BODY_BYTES:
        return 413, "That is too large."
    return None


def install(app: FastAPI) -> None:
    """Check every request before anything reads it, and put HEADERS on every response."""

    @app.middleware("http")
    async def protect(request: Request, call_next) -> Response:
        refusal = _refusal(request)
        if refusal:
            response = PlainTextResponse(refusal[1], refusal[0])
        else:
            try:
                response = await call_next(request)
            except Exception:  # caught here so that a crash page gets the headers too
                logging.getLogger(__name__).exception("request failed")
                response = PlainTextResponse("Something went wrong. See the terminal.", 500)
        response.headers.update(HEADERS)
        return response


async def require_token(request: Request) -> None:
    """App-wide dependency: every POST carries this launch's token as a form field."""
    if request.method != "POST":
        return
    sent = (await request.form()).get("token")
    expected = request.app.state.token.encode()
    if not isinstance(sent, str) or not secrets.compare_digest(sent.encode(), expected):
        raise HTTPException(403, "This page is out of date. Go back, reload it and try again.")
