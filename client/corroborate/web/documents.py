"""Document pages: pointers to original sources. The file itself is never stored."""

import hashlib
from datetime import date
from typing import BinaryIO

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import FormData, UploadFile

from corroborate import checks, store
from corroborate.model import MAX_ZIP_BYTES, Document, new_id
from corroborate.web.common import get_or_404, load, render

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


def file_matches(recorded: str, stream: BinaryIO) -> bool:
    return hash_file(stream) == recorded


def _chosen_file(form: FormData) -> UploadFile | None:
    upload = form.get("file")
    # A file box left empty still arrives, with no name.
    return upload if isinstance(upload, UploadFile) and upload.filename else None


def _read_upload(upload: UploadFile, reader):
    """reader(stream), then drop the upload. Its name and bytes are kept nowhere."""
    try:
        return reader(upload.file)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    finally:
        upload.file.close()


def _fields(form: FormData, old_hash: str = "", old_date: str = "") -> dict[str, str]:
    values = {name: str(form.get(name, "")).strip() for name in FIELDS}
    values["sha256"] = values["sha256"].lower()
    upload = _chosen_file(form)
    if upload:
        values["sha256"] = _read_upload(upload, hash_file)
        values["sha256_date"] = date.today().isoformat()
    elif not values["sha256"]:
        values["sha256_date"] = ""
    elif values["sha256"] != old_hash and values["sha256_date"] in ("", old_date):
        # The box still holds the old hash's date, which is not true of the new one.
        values["sha256_date"] = date.today().isoformat()
    return values


def _page(request: Request, document_id: str, result: str = ""):
    collection = load(request)
    document = get_or_404(collection.documents, document_id)
    citing = [
        (collection.inquiries[i], checks.state_of(collection, i).label)
        for i in checks.cited_by(collection, document_id)
    ]
    return render(request, "document.html", document=document, citing=citing, result=result)


@router.get("/documents")
def documents(request: Request):
    records = load(request).documents.values()
    ordered = sorted(records, key=lambda d: (d.title.lower(), d.id))
    return render(request, "documents.html", documents=ordered, document=None)


@router.post("/documents")
async def create(request: Request):
    document = Document(id=new_id("doc"), **_fields(await request.form()))
    store.save_record(request.app.state.root, document)
    return RedirectResponse(f"/documents/{document.id}", 303)


@router.get("/documents/{document_id}")
def view(request: Request, document_id: str):
    return _page(request, document_id)


@router.post("/documents/{document_id}")
async def update(request: Request, document_id: str):
    old = get_or_404(load(request).documents, document_id)
    form = await request.form()
    # Built new, not assigned field by field: the hash and its date are checked together.
    document = Document(
        id=old.id,
        revision=form.get("revision", ""),
        **_fields(form, old.sha256, old.sha256_date),
    )
    store.save_record(request.app.state.root, document)
    return RedirectResponse(f"/documents/{document.id}", 303)


@router.post("/documents/{document_id}/check")
async def check(request: Request, document_id: str):
    document = get_or_404(load(request).documents, document_id)
    upload = _chosen_file(await request.form())
    if not document.sha256 or not upload:
        raise HTTPException(400, "Choose a file to compare with a recorded hash.")
    if _read_upload(upload, lambda stream: file_matches(document.sha256, stream)):
        return _page(request, document_id, "This file matches the one that was cited.")
    return _page(request, document_id, "This file differs from the one that was cited.")
