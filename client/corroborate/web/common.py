"""Helpers the page routers share."""

from pathlib import Path

import jinja2
from fastapi import HTTPException, Request
from fastapi.responses import Response
from fastapi.templating import Jinja2Templates
from starlette.datastructures import FormData, UploadFile

from corroborate import store
from corroborate.model import Collection

_loader = jinja2.FileSystemLoader(Path(__file__).parent / "templates")
# Built by hand so that escaping is on for every template, whatever its file name.
templates = Jinja2Templates(env=jinja2.Environment(loader=_loader, autoescape=True))


def render(request: Request, name: str, status: int = 200, **context) -> Response:
    """A template, plus the form token."""
    context["token"] = request.app.state.token
    context["ask_doj"] = request.app.state.fetcher.asking
    return templates.TemplateResponse(request, name, context, status_code=status)


def own_page(request: Request) -> str:
    """The page that sent this request, if it was one of ours, else ""."""
    came_from = request.headers.get("referer", "")
    return came_from if came_from.startswith(f"http://127.0.0.1:{request.app.state.port}/") else ""


def load(request: Request) -> Collection:
    # Read from disk every time, so hand edits show up on reload.
    return store.load_collection(request.app.state.root)


def get_or_404(records: dict, record_id: str):
    if record_id not in records:
        raise HTTPException(404, "Not found")
    return records[record_id]


def chosen_file(form: FormData) -> UploadFile | None:
    upload = form.get("file")
    # A file box left empty still arrives, with no name.
    return upload if isinstance(upload, UploadFile) and upload.filename else None
