"""Timeline and downloads."""

import re

from fastapi import APIRouter, Request
from fastapi.responses import Response

from corroborate import export, timeline, transfer
from corroborate.model import Inquiry
from corroborate.web.common import get_or_404, load, render

router = APIRouter()


@router.get("/timeline")
def show_timeline(request: Request):
    return render(request, "timeline.html", entries=timeline.entries(load(request)))


def _attachment(content: str | bytes, media_type: str, filename: str) -> Response:
    # filename is built from a record id, fixed text or _filename's letters and digits.
    disposition = f'attachment; filename="{filename}"'
    return Response(content, media_type=media_type, headers={"Content-Disposition": disposition})


@router.get("/export.zip")
def export_all(request: Request):
    data = transfer.export_zip(request.app.state.root)
    return _attachment(data, "application/zip", "collection.zip")


def _filename(inquiry: Inquiry) -> str:
    """Readable, and safe in a header and on any system: the title's plain letters, then the id."""
    words = re.sub(r"[^a-z0-9]+", "-", inquiry.title.lower())[:40].strip("-")
    return f"{words}-{inquiry.id}" if words else inquiry.id


@router.get("/inquiries/{inquiry_id}/export.md")
def export_markdown(request: Request, inquiry_id: str):
    collection = load(request)
    inquiry = get_or_404(collection.inquiries, inquiry_id)
    text = export.to_markdown(collection, inquiry.id)
    return _attachment(text, "text/markdown", f"{_filename(inquiry)}.md")


@router.get("/inquiries/{inquiry_id}/export.zip")
def export_one(request: Request, inquiry_id: str):
    inquiry = get_or_404(load(request).inquiries, inquiry_id)
    data = transfer.export_zip(request.app.state.root, inquiry.id)
    return _attachment(data, "application/zip", f"{_filename(inquiry)}.zip")
