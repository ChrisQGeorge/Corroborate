"""Inquiry pages: the list, the read view and the editor.

The editor is one form. Every button on it saves everything on the page and some also do
one more thing, so no button can throw away what was typed elsewhere. The form carries the
version of the inquiry it was built from, so an out-of-date page cannot overwrite.
"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData

from corroborate import checks, store
from corroborate.model import (
    Collection,
    Comment,
    Exhibit,
    Inquiry,
    Line,
    When,
    by_title,
    new_id,
    next_letter,
)
from corroborate.web.common import get_or_404, load, render

router = APIRouter()


@router.get("/")
def home(request: Request):
    collection = load(request)
    listed = [
        (i, checks.state_of(collection, i.id).label)
        for i in by_title(collection.inquiries.values())
    ]
    return render(request, "home.html", collection=collection, listed=listed)


@router.post("/inquiries")
async def create(request: Request):
    form = await request.form()
    inquiry = Inquiry(id=new_id("inq"), title=form.get("title", ""))
    store.save_record(request.app.state.root, inquiry)
    return RedirectResponse(f"/inquiries/{inquiry.id}/edit", 303)


def _page(request: Request, template: str, collection: Collection, inquiry: Inquiry, **extra):
    _, basis = checks.rests_on(collection, inquiry.id)
    return render(
        request,
        template,
        collection=collection,
        inquiry=inquiry,
        version=store.version_of(inquiry),
        state=checks.state_of(collection, inquiry.id),
        problems=checks.problems(collection, inquiry.id),
        rests_on=by_title(collection.inquiries[i] for i in basis - {inquiry.id}),
        documents=by_title(collection.documents.values()),
        **extra,
    )


@router.get("/inquiries/{inquiry_id}")
def view(request: Request, inquiry_id: str):
    collection = load(request)
    return _page(request, "inquiry.html", collection, get_or_404(collection.inquiries, inquiry_id))


@router.get("/inquiries/{inquiry_id}/edit")
def edit(request: Request, inquiry_id: str):
    collection = load(request)
    inquiry = get_or_404(collection.inquiries, inquiry_id)
    # Inquiries that already rest on this one are not offered: citing them would close a circle.
    citable = [
        other
        for other in by_title(collection.inquiries.values())
        if inquiry.id not in checks.rests_on(collection, other.id)[1]
    ]
    return _page(request, "edit.html", collection, inquiry, citable=citable)


def _set(item, form: FormData, names: dict[str, str]) -> None:
    """Copy form fields onto the item. A field the form did not send is left alone."""
    for attribute, field in names.items():
        if field in form:
            setattr(item, attribute, form[field])


def _apply_existing(inquiry: Inquiry, form: FormData) -> None:
    _set(inquiry, form, {name: name for name in ("title", "note", "conclusion", "where")})
    if "when_start" in form or "when_end" in form:
        start, end = form.get("when_start", "").strip(), form.get("when_end", "").strip()
        inquiry.when = When(start=start, end=end) if start or end else None
    for exhibit in inquiry.exhibits:
        letter = exhibit.letter
        _set(exhibit, form, {"target": f"target-{letter}", "part": f"part-{letter}"})
    for line in inquiry.lines:
        if f"question-{line.id}" in form:
            _set(line, form, {"question": f"question-{line.id}", "answer": f"answer-{line.id}"})
            # No box ticked sends nothing, so this goes by the question being there.
            line.exhibits = form.getlist(f"exhibits-{line.id}")


def _add_new(inquiry: Inquiry, form: FormData) -> None:
    """The "add" boxes at the foot of each part, when something was put in them."""
    target, part = form.get("new_target", ""), form.get("new_part", "")
    if target:
        exhibit = Exhibit(letter=next_letter(inquiry), target=target, part=part)
        inquiry.exhibits.append(exhibit)
    elif part.strip():
        raise HTTPException(400, "Choose what the new exhibit points to. Nothing was saved.")

    question, answer = form.get("new_question", ""), form.get("new_answer", "")
    used = form.getlist("new_exhibits")
    if question.strip() or answer.strip() or used:
        line = Line(id=new_id("ln"), question=question, answer=answer, exhibits=used)
        inquiry.lines.append(line)

    text = form.get("comment_text", "")
    if text.strip():
        about, by = form.get("comment_line", ""), form.get("comment_by", "")
        inquiry.comments.append(Comment(id=new_id("cm"), line=about, by=by, text=text))


def _find(items: list, name: str, value: str):
    for item in items:
        if getattr(item, name) == value:
            return item
    raise HTTPException(404, "Not found")


def _act(inquiry: Inquiry, action: str, key: str) -> str:
    """Do the pressed button's own job. Returns the part of the editor to show next."""
    if action == "save":
        return key
    if action in ("withdraw", "restore"):
        inquiry.withdrawn = action == "withdraw"
    elif action == "delete-exhibit":
        # Lines keep the letter, so the page shows where the exhibit was relied on.
        inquiry.exhibits.remove(_find(inquiry.exhibits, "letter", key))
        return "exhibits"
    elif action == "delete-comment":
        inquiry.comments.remove(_find(inquiry.comments, "id", key))
        return "comments"
    elif action == "delete-line":
        inquiry.lines.remove(_find(inquiry.lines, "id", key))
        inquiry.comments = [c for c in inquiry.comments if c.line != key]
        return "lines"
    elif action in ("move-up", "move-down"):
        here = inquiry.lines.index(_find(inquiry.lines, "id", key))
        there = here - 1 if action == "move-up" else here + 1
        if 0 <= there < len(inquiry.lines):
            inquiry.lines[here], inquiry.lines[there] = inquiry.lines[there], inquiry.lines[here]
        return key
    else:
        raise HTTPException(400, "Unknown button.")
    return ""


@router.post("/inquiries/{inquiry_id}")
async def change(request: Request, inquiry_id: str):
    inquiry = get_or_404(load(request).inquiries, inquiry_id)
    form = await request.form()
    version = form.get("version", "")
    # A button's value is "action" or "action:which".
    action, _, key = form.get("action", "save").partition(":")
    if action == "delete-inquiry":
        store.delete_record(request.app.state.root, inquiry.id, version)
        return RedirectResponse("/", 303)
    cited = {exhibit.target for exhibit in inquiry.exhibits}
    _apply_existing(inquiry, form)
    _add_new(inquiry, form)
    anchor = _act(inquiry, action, key)
    store.save_record(request.app.state.root, inquiry, version)  # refuses circles and stale pages
    # Only for what this save newly cites, so that saving again does not ask DOJ again.
    for target in sorted({exhibit.target for exhibit in inquiry.exhibits} - cited):
        request.app.state.fetcher.request(target)
    return RedirectResponse(f"/inquiries/{inquiry.id}/edit" + (f"#{anchor}" if anchor else ""), 303)
