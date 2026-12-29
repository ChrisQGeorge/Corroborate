"""Signing from the browser: what a signature covers, what is signed already, and the form.

It is a POST like any other change, so it needs this launch's token and our own Origin.
"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from corroborate import review, signing, store
from corroborate.web.common import get_or_404, load, render

router = APIRouter()


@router.get("/inquiries/{inquiry_id}/reviews")
def show_reviews(request: Request, inquiry_id: str, signed: str = ""):
    root = request.app.state.root
    collection = load(request)
    inquiry = get_or_404(collection.inquiries, inquiry_id)
    records, problem = {}, ""
    try:
        records = review.reviewed(root, collection, inquiry_id)
    except store.StoreError as error:
        problem = str(error)
    found, bad = review.statements(root, inquiry_id)
    now = {kind: review.covers(collection, kind, records) for kind in signing.KINDS}
    covered = []  # (link, title, hash) for each file
    for path, sha in sorted(records.items()):
        kind, record_id = path.removesuffix(".toml").split("/")
        title = collection.records[record_id].title
        covered.append((f"/{kind}/{record_id}", title, sha))
    submissions = [
        (signing.submission_id(s), s.key[:16])
        for s in found.values()
        if s.kind == "submit" and s.records == records
    ]
    return render(
        request,
        "reviews.html",
        inquiry=inquiry,
        problem=problem,
        covered=covered,
        reviewed=review.digest(records),
        statements=[(s.kind, s.key[:16], s.records == now[s.kind]) for s in found.values()],
        sent_back=bool(records and review.sent_back(collection, records, found)),
        bad=bad,
        submissions=sorted(submissions),
        has_key=request.app.state.key.is_file(),
        signed=signed if signed in signing.KINDS else "",
    )


@router.post("/inquiries/{inquiry_id}/reviews")
async def sign_review(request: Request, inquiry_id: str):
    form = await request.form()
    get_or_404(load(request).inquiries, inquiry_id)
    kind = form.get("action")
    if kind not in signing.KINDS:
        raise HTTPException(400, "Unknown action")
    try:
        private = signing.load_key(request.app.state.key, str(form.get("passphrase", "")))
    except OSError:
        raise HTTPException(400, "No key yet. Run: corroborate keygen") from None
    except ValueError as error:  # its messages never hold the passphrase
        raise HTTPException(400, str(error)) from None
    submission = str(form.get("submission", "")) or None
    expect = str(form.get("reviewed", ""))
    review.add_statement(request.app.state.root, kind, inquiry_id, private, submission, expect)
    return RedirectResponse(f"/inquiries/{inquiry_id}/reviews?signed={kind}", 303)
