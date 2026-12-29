"""Timeline, downloads and import."""

import re
import secrets

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from corroborate import export, signing, timeline, transfer
from corroborate.model import MAX_ZIP_BYTES, Collection, Inquiry
from corroborate.web.common import chosen_file, get_or_404, load, render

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


@router.get("/import")
def show_import(
    request: Request, added: int | None = None, replaced: int = 0, kept: int = 0, signed: int = 0
):
    counts = {"added": added, "replaced": replaced, "kept": kept, "signed": signed}
    return render(request, "import.html", **counts)


def _preview(request: Request, incoming: Collection, status: int = 200, message: str = ""):
    """Show what importing would do, and hold exactly that until it is confirmed."""
    local = transfer.load_local(request.app.state.root)
    plan = transfer.plan_import(local, incoming)
    import_id = secrets.token_hex(8)
    request.app.state.pending_import = (import_id, incoming, plan)  # one at a time
    titles = transfer.titles_of(incoming, local)
    records = [incoming.records[i] for i in plan.new]
    new = [(r.id, r.title, transfer.describe(r, titles)) for r in records]
    return render(
        request,
        "import.html",
        status,
        message=message,
        import_id=import_id,
        plan=plan,
        new=new,
        signed=[signing.read_statement(incoming.signatures[n]) for n in plan.signatures],
        titles=titles,
        info=incoming.info,
    )


@router.post("/import")
async def preview_import(request: Request):
    upload = chosen_file(await request.form())
    if not upload:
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
    replace = set(form.getlist("replace"))
    try:
        if form.get("import_id") != import_id:
            raise transfer.PlanChanged
        written = transfer.apply_import(request.app.state.root, incoming, plan, replace)
    except transfer.PlanChanged:
        message = "That preview was out of date, so nothing was imported. Check this one."
        return _preview(request, incoming, 409, message)
    request.app.state.pending_import = None
    added, replaced = len(plan.new), len(written) - len(plan.new)
    kept = len(plan.changed) - replaced
    counts = f"added={added}&replaced={replaced}&kept={kept}&signed={len(plan.signatures)}"
    return RedirectResponse(f"/import?{counts}", 303)
