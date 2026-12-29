"""Inquiry pages: the list and the read view."""

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from corroborate import checks, store
from corroborate.model import (
    Collection,
    Inquiry,
    by_title,
    new_id,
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
    return RedirectResponse(f"/inquiries/{inquiry.id}", 303)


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
