"""Inquiry pages: the list, the read view and the editor.

Each form on the editor changes one thing. It carries the revision the page was built
from, so a save from an out-of-date page is refused instead of overwriting.
"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from corroborate import checks, store
from corroborate.model import Comment, Exhibit, Inquiry, Line, When, new_id, next_letter
from corroborate.web.common import get_or_404, load, render

router = APIRouter()


@router.get("/")
def home(request: Request):
    collection = load(request)
    ordered = sorted(collection.inquiries.values(), key=lambda i: (i.title.lower(), i.id))
    listed = [(i, checks.state_of(collection, i.id).label) for i in ordered]
    return render(request, "home.html", collection=collection, listed=listed)


@router.post("/inquiries")
async def create(request: Request):
    form = await request.form()
    inquiry = Inquiry(id=new_id("inq"), title=form.get("title", ""))
    return _save(request, inquiry)


def _page(request: Request, template: str, inquiry_id: str):
    collection = load(request)
    inquiry = get_or_404(collection.inquiries, inquiry_id)
    _, basis = checks.cited(collection, inquiry_id)
    rests_on = [collection.inquiries[i] for i in basis - {inquiry_id}]
    # Download links appear only once those routes exist.
    exports = [
        name
        for name in ("export.md", "export.zip")
        if any(r.startswith("/inquiries/") and r.endswith(name) for r in request.app.state.routes)
    ]
    return render(
        request,
        template,
        collection=collection,
        inquiry=inquiry,
        state=checks.state_of(collection, inquiry_id),
        problems=checks.problems(collection, inquiry_id),
        rests_on=sorted(rests_on, key=lambda i: (i.title.lower(), i.id)),
        exports=exports,
    )


@router.get("/inquiries/{inquiry_id}")
def view(request: Request, inquiry_id: str):
    return _page(request, "inquiry.html", inquiry_id)


@router.get("/inquiries/{inquiry_id}/edit")
def edit(request: Request, inquiry_id: str):
    return _page(request, "edit.html", inquiry_id)


async def _posted(request: Request, inquiry_id: str):
    """The inquiry to change, and the form. The revision is the one the page showed."""
    inquiry = get_or_404(load(request).inquiries, inquiry_id)
    form = await request.form()
    inquiry.revision = form.get("revision", "")
    return inquiry, form


def _save(request: Request, inquiry: Inquiry, anchor: str = ""):
    store.save_record(request.app.state.root, inquiry)  # refuses cycles and stale pages
    return RedirectResponse(f"/inquiries/{inquiry.id}/edit{anchor}", 303)


def _find(items: list, name: str, value: str):
    for item in items:
        if getattr(item, name) == value:
            return item
    raise HTTPException(404, "Not found")


@router.post("/inquiries/{inquiry_id}")
async def update(request: Request, inquiry_id: str):
    inquiry, form = await _posted(request, inquiry_id)
    for name in ("title", "note", "conclusion", "where"):
        setattr(inquiry, name, form.get(name, ""))
    start, end = form.get("when_start", "").strip(), form.get("when_end", "").strip()
    inquiry.when = When(start=start, end=end) if start or end else None
    return _save(request, inquiry)


# Exhibits


@router.post("/inquiries/{inquiry_id}/exhibits")
async def add_exhibit(request: Request, inquiry_id: str):
    inquiry, form = await _posted(request, inquiry_id)
    exhibit = Exhibit(
        letter=next_letter(inquiry), target=form.get("target", ""), part=form.get("part", "")
    )
    inquiry.exhibits.append(exhibit)
    return _save(request, inquiry, "#exhibits")


@router.post("/inquiries/{inquiry_id}/exhibits/{letter}")
async def update_exhibit(request: Request, inquiry_id: str, letter: str):
    inquiry, form = await _posted(request, inquiry_id)
    exhibit = _find(inquiry.exhibits, "letter", letter)
    exhibit.target = form.get("target", "")
    exhibit.part = form.get("part", "")
    return _save(request, inquiry, "#exhibits")


@router.post("/inquiries/{inquiry_id}/exhibits/{letter}/delete")
async def delete_exhibit(request: Request, inquiry_id: str, letter: str):
    inquiry, _ = await _posted(request, inquiry_id)
    # Lines keep the letter, so the page shows where the exhibit was relied on.
    inquiry.exhibits.remove(_find(inquiry.exhibits, "letter", letter))
    return _save(request, inquiry, "#exhibits")


# Lines


@router.post("/inquiries/{inquiry_id}/lines")
async def add_line(request: Request, inquiry_id: str):
    inquiry, form = await _posted(request, inquiry_id)
    line = Line(
        id=new_id("ln"),
        question=form.get("question", ""),
        answer=form.get("answer", ""),
        exhibits=form.getlist("exhibits"),
    )
    inquiry.lines.append(line)
    return _save(request, inquiry, f"#{line.id}")


@router.post("/inquiries/{inquiry_id}/lines/{line_id}")
async def update_line(request: Request, inquiry_id: str, line_id: str):
    inquiry, form = await _posted(request, inquiry_id)
    line = _find(inquiry.lines, "id", line_id)
    line.question = form.get("question", "")
    line.answer = form.get("answer", "")
    line.exhibits = form.getlist("exhibits")
    return _save(request, inquiry, f"#{line.id}")


@router.post("/inquiries/{inquiry_id}/lines/{line_id}/move")
async def move_line(request: Request, inquiry_id: str, line_id: str):
    inquiry, form = await _posted(request, inquiry_id)
    here = inquiry.lines.index(_find(inquiry.lines, "id", line_id))
    there = here - 1 if form.get("direction") == "up" else here + 1
    if 0 <= there < len(inquiry.lines):
        inquiry.lines[here], inquiry.lines[there] = inquiry.lines[there], inquiry.lines[here]
    return _save(request, inquiry, f"#{line_id}")


@router.post("/inquiries/{inquiry_id}/lines/{line_id}/delete")
async def delete_line(request: Request, inquiry_id: str, line_id: str):
    inquiry, _ = await _posted(request, inquiry_id)
    inquiry.lines.remove(_find(inquiry.lines, "id", line_id))
    inquiry.comments = [c for c in inquiry.comments if c.line != line_id]
    return _save(request, inquiry, "#lines")


# Review: comments and withdrawal


@router.post("/inquiries/{inquiry_id}/comments")
async def add_comment(request: Request, inquiry_id: str):
    inquiry, form = await _posted(request, inquiry_id)
    comment = Comment(
        id=new_id("cm"),
        line=form.get("line", ""),
        by=form.get("by", ""),
        text=form.get("text", ""),
    )
    inquiry.comments.append(comment)
    return _save(request, inquiry, "#comments")


@router.post("/inquiries/{inquiry_id}/comments/{comment_id}/delete")
async def delete_comment(request: Request, inquiry_id: str, comment_id: str):
    inquiry, _ = await _posted(request, inquiry_id)
    inquiry.comments.remove(_find(inquiry.comments, "id", comment_id))
    return _save(request, inquiry, "#comments")


@router.post("/inquiries/{inquiry_id}/withdraw")
async def withdraw(request: Request, inquiry_id: str):
    inquiry, form = await _posted(request, inquiry_id)
    inquiry.withdrawn = form.get("withdrawn") == "yes"
    return _save(request, inquiry)
