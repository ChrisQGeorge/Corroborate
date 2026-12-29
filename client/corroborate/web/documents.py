"""Document pages: pointers to original sources. The file itself is never stored."""

import hashlib
from datetime import date
from typing import BinaryIO

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData, UploadFile

from corroborate import checks, doj, fetch, store
from corroborate.model import MAX_ZIP_BYTES, Document, by_title, new_id
from corroborate.web.common import chosen_file, get_or_404, load, render

router = APIRouter()

MAX_HASH_BYTES = MAX_ZIP_BYTES  # fits inside the request limit that is already enforced
FIELDS = ("title", "url", "source_id", "publisher", "date", "notes", "sha256", "sha256_date")


def hash_file(stream: BinaryIO, limit: int = MAX_HASH_BYTES) -> str:
    """SHA-256 as hex. ValueError past the limit. Writes nothing."""
    digest, size = hashlib.sha256(), 0
    while chunk := stream.read(1024 * 1024):
        size += len(chunk)
        if size > limit:
            raise ValueError(
                f"That file is over {limit // 1_000_000} MB. "
                "Take its SHA-256 with another tool and type it in."
            )
        digest.update(chunk)
    return digest.hexdigest()


def _hash_upload(upload: UploadFile) -> str:
    """Hash it, then drop it. Its name and bytes are kept nowhere."""
    try:
        return hash_file(upload.file)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    finally:
        upload.file.close()


def _hash_and_date(
    values: dict[str, str], upload: UploadFile | None, old_hash: str, old_date: str
) -> None:
    """A chosen file wins over a typed hash, and a new hash is dated today."""
    today = date.today().isoformat()
    if upload:
        values["sha256"] = _hash_upload(upload)
        values["sha256_date"] = today
    elif not values["sha256"]:
        values["sha256_date"] = ""
    elif values["sha256"] != old_hash and values["sha256_date"] in ("", old_date):
        # The box still holds the old hash's date, which is not true of the new one.
        values["sha256_date"] = today


def _fill_link(values: dict[str, str], old_source_id: str) -> None:
    """Offer the DOJ address. A link the user typed is never replaced."""
    # An address filled in for the old number is ours, so it follows a corrected number.
    if values["url"] in ("", doj.link(old_source_id)):
        values["url"] = doj.link(values["source_id"])


def _fields(form: FormData, old: Document | None = None) -> dict[str, str]:
    old_hash, old_date = (old.sha256, old.sha256_date) if old else ("", "")
    values = {name: str(form.get(name, "")).strip() for name in FIELDS}
    values["sha256"] = values["sha256"].lower()
    upload = chosen_file(form)
    _hash_and_date(values, upload, old_hash, old_date)
    # Choosing a file here looks much like checking one, so it must not replace a hash unasked.
    if upload and old_hash and values["sha256"] != old_hash and not form.get("replace_hash"):
        raise HTTPException(
            400,
            "This file differs from the one that was cited, so nothing was saved. "
            "To record this file instead, also tick “Replace the recorded hash”.",
        )
    _fill_link(values, old.source_id if old else "")
    return values


def _page(request: Request, document_id: str, result: str = ""):
    collection = load(request)
    document = get_or_404(collection.documents, document_id)
    citing = [
        (collection.inquiries[i], checks.state_of(collection, i).label)
        for i in checks.cited_by(collection, document_id)
    ]
    return render(
        request,
        "document.html",
        document=document,
        version=store.version_of(document),
        citing=citing,
        result=result,
        wants_hash=fetch.wants_hash(collection, document),
        consent=request.app.state.fetcher.consent(),
        fetch_status=request.app.state.fetcher.status.get(document_id, ""),
        doj_note=doj.note(document.source_id),
        doj_link=doj.link(document.source_id),
    )


@router.get("/documents")
def list_documents(request: Request):
    ordered = by_title(load(request).documents.values())
    return render(request, "documents.html", documents=ordered, document=None)


@router.post("/documents")
async def create(request: Request):
    document = Document(id=new_id("doc"), **_fields(await request.form()))
    store.save_record(request.app.state.root, document)
    request.app.state.fetcher.request(document.id)
    return RedirectResponse(f"/documents/{document.id}", 303)


@router.get("/documents/{document_id}")
def view(request: Request, document_id: str):
    return _page(request, document_id)


@router.post("/documents/{document_id}")
async def update(request: Request, document_id: str):
    old = get_or_404(load(request).documents, document_id)
    form = await request.form()
    # Built new, not assigned field by field: the hash and its date are checked together.
    fields = _fields(form, old)
    document = Document(id=old.id, revision=old.revision, **fields)
    store.save_record(request.app.state.root, document, form.get("version", ""))
    request.app.state.fetcher.request(document.id)
    return RedirectResponse(f"/documents/{document.id}", 303)


@router.post("/documents/{document_id}/delete")
async def delete(request: Request, document_id: str):
    get_or_404(load(request).documents, document_id)
    version = (await request.form()).get("version", "")
    store.delete_record(request.app.state.root, document_id, version)
    return RedirectResponse("/documents", 303)


@router.post("/documents/{document_id}/check")
async def check(request: Request, document_id: str):
    document = get_or_404(load(request).documents, document_id)
    upload = chosen_file(await request.form())
    if not document.sha256 or not upload:
        raise HTTPException(400, "Choose a file to compare with a recorded hash.")
    if _hash_upload(upload) == document.sha256:
        return _page(request, document_id, "This file matches the one that was cited.")
    return _page(request, document_id, "This file differs from the one that was cited.")
