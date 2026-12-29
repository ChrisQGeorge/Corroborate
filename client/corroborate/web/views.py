"""Timeline, downloads and import."""

from fastapi import APIRouter, Request
from fastapi.responses import Response

from corroborate import export, timeline, transfer
from corroborate.web.common import get_or_404, load, render

router = APIRouter()


@router.get("/timeline")
def show_timeline(request: Request):
    return render(request, "timeline.html", entries=timeline.entries(load(request)))


def _attachment(content: str | bytes, media_type: str, filename: str) -> Response:
    # filename is built from a record id or fixed text, never from anything typed.
    disposition = f'attachment; filename="{filename}"'
    return Response(content, media_type=media_type, headers={"Content-Disposition": disposition})


@router.get("/export.zip")
def export_all(request: Request):
    data = transfer.export_zip(request.app.state.root)
    return _attachment(data, "application/zip", "collection.zip")


@router.get("/inquiries/{inquiry_id}/export.md")
def export_markdown(request: Request, inquiry_id: str):
    collection = load(request)
    inquiry = get_or_404(collection.inquiries, inquiry_id)
    text = export.to_markdown(collection, inquiry.id)
    return _attachment(text, "text/markdown", f"{inquiry.id}.md")


@router.get("/inquiries/{inquiry_id}/export.zip")
def export_one(request: Request, inquiry_id: str):
    inquiry = get_or_404(load(request).inquiries, inquiry_id)
    data = transfer.export_zip(request.app.state.root, inquiry.id)
    return _attachment(data, "application/zip", f"{inquiry.id}.zip")
