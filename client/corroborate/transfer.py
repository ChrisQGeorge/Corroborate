"""Sharing a collection, or one inquiry and what it rests on, as a zip.

An imported zip is hostile: it is never unpacked to disk, it is checked whole before
anything is written, and nothing is replaced unless the user saw the change and chose it.
"""

import difflib
import io
import re
import stat
import zipfile
from pathlib import Path

from . import checks, model, store
from .model import Change, Collection, ImportPlan, Record

# The only names a zip may hold. They allow no "..", absolute path, backslash, drive
# letter or upper case, so no two of them can land on the same file on any system.
_NAME = rf"collection\.toml|documents/{model.DOCUMENT_ID}\.toml|inquiries/{model.INQUIRY_ID}\.toml"
_FOLDERS = ("documents/", "inquiries/")  # entries some zip tools add; ignored
# Other compression methods can unpack without bound from a single read.
_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


class ImportRefused(store.StoreError):
    """The zip, or what importing it would do, is not acceptable. Nothing was written."""


def export_zip(root: Path, inquiry_id: str | None = None) -> bytes:
    """The whole collection, or one inquiry with all it cites. Broken files are left out."""
    collection = store.load_collection(root)
    documents, inquiries = set(collection.documents), set(collection.inquiries)
    if inquiry_id is not None:
        if inquiry_id not in collection.inquiries:
            raise KeyError(inquiry_id)
        documents, inquiries = checks.cited(collection, inquiry_id)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("collection.toml", store.dump_record(collection.info))
        for folder, ids in (("documents", documents), ("inquiries", inquiries)):
            for record_id in sorted(ids):
                record = getattr(collection, folder)[record_id]
                archive.writestr(f"{folder}/{record_id}.toml", store.dump_record(record))
    return buffer.getvalue()


def _check_entry(entry: zipfile.ZipInfo) -> None:
    # orig_filename is the name as stored; zipfile tidies .filename, differently per system.
    name = entry.orig_filename
    shown = repr(name[:80])
    if not re.fullmatch(_NAME, name):
        raise ImportRefused(f"{shown} is not a collection file.")
    if stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG):
        raise ImportRefused(f"{shown} is a link or special file.")
    if entry.flag_bits & 0x1:
        raise ImportRefused(f"{shown} is encrypted.")
    if entry.compress_type not in _METHODS:
        raise ImportRefused(f"{shown} uses an unsupported compression method.")


def _unpack(data: bytes) -> dict[str, bytes]:
    """Name to contents, with every limit counted on the bytes actually read."""
    files: dict[str, bytes] = {}
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = [e for e in archive.infolist() if e.orig_filename not in _FOLDERS]
        if len(entries) > model.MAX_FILES:
            raise ImportRefused("The zip holds too many files.")
        for entry in entries:
            _check_entry(entry)
            if entry.filename in files:
                raise ImportRefused(f"{entry.filename} is in the zip twice.")
            with archive.open(entry) as file:
                content = file.read(model.MAX_FILE_BYTES + 1)
            total += len(content)
            if len(content) > model.MAX_FILE_BYTES:
                raise ImportRefused(f"{entry.filename} is too large.")
            if total > model.MAX_TOTAL_BYTES:
                raise ImportRefused("The zip unpacks to too much data.")
            files[entry.filename] = content
    return files


def read_zip(data: bytes) -> Collection:
    """Everything in the zip, all of it valid. Otherwise ImportRefused."""
    if len(data) > model.MAX_ZIP_BYTES:
        raise ImportRefused("The zip is too large.")
    try:
        files = _unpack(data)
    except ImportRefused:
        raise
    except Exception:  # noqa: BLE001 - zipfile raises many types on damaged input
        raise ImportRefused("This is not a readable zip file.") from None
    if "collection.toml" not in files:
        raise ImportRefused("The zip has no collection.toml.")
    collection = Collection()
    for name, content in files.items():
        folder, _, file_name = name.rpartition("/")
        try:
            record = store.parse_record(folder or "collection", content)
        except ValueError as error:
            raise ImportRefused(f"{name}: {str(error)[:300]}") from None
        if not folder:
            collection.info = record
        elif file_name != f"{record.id}.toml":
            raise ImportRefused(f"{name}: the id inside does not match the file name.")
        else:
            getattr(collection, folder)[record.id] = record
    return collection


def _content(record: Record) -> dict:
    return record.model_dump(exclude={"revision", "updated"})


def _change(local: Record, incoming: Record) -> Change:
    before, after = (store.dump_record(r).decode().split("\n") for r in (local, incoming))
    relation = "both changed"
    if incoming.revision != local.revision:
        relation = "newer" if incoming.revision > local.revision else "older"
    return Change(
        id=local.id,
        title=incoming.title,
        local_revision=local.revision,
        incoming_revision=incoming.revision,
        relation=relation,
        diff=list(difflib.unified_diff(before, after, "current", "incoming", lineterm="")),
    )


def plan_import(local: Collection, incoming: Collection) -> ImportPlan:
    """What an import would add, leave alone, or replace if asked."""
    plan = ImportPlan()
    existing = {**local.documents, **local.inquiries}
    for record_id, record in {**incoming.documents, **incoming.inquiries}.items():
        if record_id not in existing:
            plan.new.append(record_id)
        elif _content(record) == _content(existing[record_id]):
            plan.same.append(record_id)
        else:
            plan.changed.append(_change(existing[record_id], record))
    return plan


def _check_writes(root: Path, local: Collection, writes: list[Record]) -> None:
    """Everything that could stop a write part way is looked for before the first one."""
    merged = {**local.documents, **local.inquiries}
    for record in writes:
        path = store.record_path(root, record.id)
        if path.parent.is_symlink():
            raise ImportRefused(f"{path.parent.name} is a link; nothing was imported.")
        if record.id not in merged and (path.exists() or path.is_symlink()):
            raise ImportRefused(f"{path.name} exists here but is damaged; nothing was imported.")
        try:
            store.parse_record(path.parent.name, store.dump_record(record))
        except ValueError:
            raise ImportRefused(f"{path.name} cannot be saved; nothing was imported.") from None
        merged[record.id] = record
    sizes = [len(store.dump_record(record)) for record in merged.values()]
    if len(sizes) > store.MAX_RECORDS or sum(sizes) > model.MAX_TOTAL_BYTES:
        raise ImportRefused("The collection would be over its size limit; nothing was imported.")
    inquiries = {i: r for i, r in merged.items() if i.startswith("inq-")}
    if cycle := checks.find_cycle(inquiries):
        names = ", ".join(f"“{inquiries[i].title}”" for i in cycle)
        raise store.CycleError(f"Not imported: these inquiries would cite each other: {names}")


def apply_import(
    root: Path, incoming: Collection, plan: ImportPlan, replace: set[str]
) -> list[str]:
    """Write the new records and the changed ones named in replace. Returns the ids written.

    plan is what the user was shown; if the collection no longer matches it, nothing happens.
    """
    local = store.load_collection(root)
    if plan_import(local, incoming) != plan:
        raise ImportRefused("The collection changed since the preview; nothing was imported.")
    records = {**incoming.documents, **incoming.inquiries}
    chosen = [change.id for change in plan.changed if change.id in replace]
    writes = [records[record_id] for record_id in [*plan.new, *chosen]]
    _check_writes(root, local, writes)
    for record in writes:
        store.write_record(root, record)  # keeps the sender's revision
    return [record.id for record in writes]
