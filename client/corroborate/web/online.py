"""The question about DOJ, the setting, and the button that gets one hash."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from corroborate.web.common import get_or_404, load, own_page, render

router = APIRouter()


@router.get("/doj")
def setting(request: Request):
    return render(request, "doj.html", consent=request.app.state.fetcher.consent())


@router.post("/doj")
async def answer(request: Request):
    choice = (await request.form()).get("answer")
    if choice not in ("yes", "no"):
        raise HTTPException(400, "Choose yes or no.")
    request.app.state.fetcher.set_consent(choice == "yes")
    return RedirectResponse(own_page(request) or "/doj", 303)


@router.post("/documents/{document_id}/fetch")
async def fetch_one(request: Request, document_id: str):
    get_or_404(load(request).documents, document_id)
    request.app.state.fetcher.request(document_id)
    return RedirectResponse(f"/documents/{document_id}", 303)
