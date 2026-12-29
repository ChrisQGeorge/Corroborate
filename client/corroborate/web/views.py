"""Timeline, downloads and import."""

import secrets

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response
from starlette.datastructures import UploadFile

from corroborate import export, timeline, transfer
from corroborate.model import MAX_ZIP_BYTES, Collection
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


@router.get("/import")
def show_import(request: Request, written: int | None = None):
    return render(request, "import.html", written=written)


def _preview(request: Request, incoming: Collection, status: int = 200, message: str = ""):
    """Show what importing would do, and hold exactly that until it is confirmed."""
    plan = transfer.plan_import(load(request), incoming)
    import_id = secrets.token_hex(8)
    request.app.state.pending_import = (import_id, incoming, plan)  # one at a time
    return render(
        request,
        "import.html",
        status,
        message=message,
        import_id=import_id,
        plan=plan,
        records={**incoming.documents, **incoming.inquiries},
    )


@router.post("/import")
async def preview_import(request: Request):
    upload = (await request.form()).get("file")
    if not isinstance(upload, UploadFile) or not upload.filename:
        raise transfer.ImportRefused("Choose a zip file first.")
    try:
        data = upload.file.read(MAX_ZIP_BYTES + 1)  # read_zip refuses the extra byte
    finally:
        upload.file.close()
    return _preview(request, transfer.read_zip(data))


@router.post("/import/apply")
async def apply_import(request: Request):
    form = await request.form()
    pending = request.app.state.pending_import
    if pending is None:
        message = "Nothing is waiting to be imported. Choose the zip again."
        return render(request, "import.html", 409, message=message)
    import_id, incoming, plan = pending
    stale = form.get("import_id") != import_id
    if stale or transfer.plan_import(load(request), incoming) != plan:
        message = "That preview was out of date, so nothing was imported. Check this one."
        return _preview(request, incoming, 409, message)
    replace = set(form.getlist("replace"))
    written = transfer.apply_import(request.app.state.root, incoming, plan, replace)
    request.app.state.pending_import = None
    return RedirectResponse(f"/import?written={len(written)}", status_code=303)
