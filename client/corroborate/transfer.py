"""Sharing a collection, or one inquiry and what it rests on, as a zip.

An imported zip is hostile: it is never unpacked to disk, it is checked whole before
anything is written, and nothing is replaced unless the user saw the change and chose it.
"""

import hashlib
import io
import re
import stat
import zipfile
from collections.abc import Iterable, Mapping
from pathlib import Path

from . import checks, model, review, signing, store
from .model import Change, Collection, CollectionInfo, ImportPlan, Inquiry, Record

# The only names a zip may hold. They allow no "..", absolute path, backslash, drive
# letter or upper case, so no two of them can land on the same file on any system.
_NAME = (
    rf"collection\.toml|documents/{model.DOCUMENT_ID}\.toml|inquiries/{model.INQUIRY_ID}\.toml"
    rf"|signatures/{model.INQUIRY_ID}/[0-9a-f]{{64}}\.sig"
)
# Folder entries some zip tools add; ignored.
_FOLDERS = rf"documents/|inquiries/|signatures/(?:{model.INQUIRY_ID}/)?"
# Other compression methods can unpack without bound from a single read.
_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


class ImportRefused(store.StoreError):
    """The zip, or what importing it would do, is not acceptable. Nothing was written."""


class PlanChanged(ImportRefused):
    """The collection is no longer what the preview was made from."""


def export_zip(root: Path, inquiry_id: str | None = None) -> bytes:
    """The whole collection, or one inquiry with all it cites. Broken files are left out."""
    collection = store.load_collection(root)
    documents, inquiries = set(collection.documents), set(collection.inquiries)
    if inquiry_id is not None:
        if inquiry_id not in collection.inquiries:
            raise KeyError(inquiry_id)
        documents, inquiries = checks.rests_on(collection, inquiry_id)
    records = collection.records
    signatures = {
        name: statement.data
        for inquiry in inquiries
        for name, statement in review.statements(root, inquiry)[0].items()
    }
    return zip_bytes(collection.info, [records[i] for i in documents | inquiries], signatures)


def zip_bytes(
    info: CollectionInfo, records: Iterable[Record], signatures: Mapping[str, bytes] = {}
) -> bytes:
    """A collection zip of exactly these records. signatures is name in the zip to contents."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zipped:
        zipped.writestr("collection.toml", store.dump_record(info))
        for record in sorted(records, key=lambda r: r.id):  # "doc-..." sorts before "inq-..."
            name = store.record_path(Path(), record.id).as_posix()
            zipped.writestr(name, store.dump_record(record))
        for name, content in sorted(signatures.items()):
            zipped.writestr(name, content)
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
    with zipfile.ZipFile(io.BytesIO(data)) as zipped:
        entries = [e for e in zipped.infolist() if not re.fullmatch(_FOLDERS, e.orig_filename)]
        # Statements are counted apart: a reviewed collection has several for each record.
        plain = sum(not e.orig_filename.startswith("signatures/") for e in entries)
        if plain > model.MAX_FILES or len(entries) > 5 * model.MAX_FILES:
            raise ImportRefused("The zip holds too many files.")
        for entry in entries:
            _check_entry(entry)
            if entry.filename in files:
                raise ImportRefused(f"{entry.filename} is in the zip twice.")
            with zipped.open(entry) as file:
                content = file.read(model.MAX_FILE_BYTES + 1)
            total += len(content)
            if len(content) > model.MAX_FILE_BYTES:
                raise ImportRefused(f"{entry.filename} is too large.")
            if total > model.MAX_TOTAL_BYTES:
                raise ImportRefused("The zip unpacks to too much data.")
            files[entry.filename] = content
    return files


def _check_statement(name: str, content: bytes) -> None:
    _, inquiry, file_name = name.split("/")
    try:
        statement = signing.read_statement(content)
    except ValueError:
        raise ImportRefused(f"{name} is not a validly signed statement.") from None
    if file_name != signing.file_name(content) or statement.inquiry != inquiry:
        raise ImportRefused(f"{name}: the statement does not belong under that name.")


def load_local(root: Path) -> Collection:
    """The collection as an import compares it: with the names of the statements it has."""
    collection = store.load_collection(root)
    # Only good files count as present, so importing a good copy repairs a damaged one.
    folders = [folder.name for folder in root.glob("signatures/*")]
    names = [name for i in folders for name in review.statements(root, i)[0]]
    collection.signatures = dict.fromkeys(names, b"")
    return collection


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
        if folder.startswith("signatures/"):
            _check_statement(name, content)
            collection.signatures[name] = content
            continue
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


def describe(record: Record, titles: dict[str, str]) -> dict[str, tuple[str, str]]:
    """A record as readable parts: key -> (name shown, text).

    The key (a field name, exhibit letter, line id or comment id) is the same on both sides
    for the same part.
    """
    skip = {"id", "revision", "updated", "when", "exhibits", "lines", "comments"}
    values = record.model_dump(exclude=skip)
    parts = {
        name: (name.replace("_", " ").capitalize(), str(value))
        for name, value in values.items()
        if value not in ("", False)
    }
    if not isinstance(record, Inquiry):
        return parts
    if record.when:
        parts["when"] = ("When", record.when.text)
    for exhibit in record.exhibits:
        text = f"{titles.get(exhibit.target, exhibit.target)} ({exhibit.target})\n{exhibit.part}".strip()
        parts[exhibit.letter] = (f"Exhibit {exhibit.letter}", text)
    numbers = {}
    for number, line in enumerate(record.lines, 1):
        numbers[line.id] = f"line {number}"
        used = ", ".join(line.exhibits) or "none"
        text = f"{line.question}\nAnswer: {line.answer or '(open gap)'}\nExhibits: {used}"
        parts[line.id] = (f"Line {number}", text)
    for comment in record.comments:
        about = numbers.get(comment.line, "the inquiry")
        by = f" by {comment.by}" if comment.by else ""
        parts[comment.id] = (f"Comment on {about}{by}", comment.text)
    return parts


def _order(local: Record, incoming: Record) -> tuple[list[str], list[str]]:
    """The lines both sides have, in each side's order."""
    if not isinstance(local, Inquiry):
        return [], []
    mine, theirs = [line.id for line in local.lines], [line.id for line in incoming.lines]
    return [i for i in mine if i in theirs], [i for i in theirs if i in mine]


def _change(local: Record, incoming: Record, titles: dict[str, str]) -> Change:
    before, after = describe(local, titles), describe(incoming, titles)
    fields = []
    for key in {**before, **after}:
        name, old = before.get(key, ("", ""))
        new_name, new = after.get(key, ("", ""))
        # The name counts too: a comment moved to another line keeps its text.
        if (name, old) != (new_name, new):
            fields.append((new_name or name, old, new))
    mine, theirs = _order(local, incoming)
    if mine != theirs:
        fields.append(("Order of the lines", "as you have it", "reordered"))
    if not fields:
        # What is left is exhibits or comments listed in another order. Never show nothing.
        fields.append(("Order", "as you have it", "reordered"))
    relation = "both changed"
    if incoming.revision != local.revision:
        relation = "newer" if incoming.revision > local.revision else "older"
    return Change(
        id=local.id,
        title=incoming.title,
        local_revision=local.revision,
        incoming_revision=incoming.revision,
        relation=relation,
        fields=fields,
    )


def titles_of(*collections: Collection) -> dict[str, str]:
    return {i: record.title for c in collections for i, record in c.records.items()}


def plan_import(local: Collection, incoming: Collection) -> ImportPlan:
    """What an import would add, leave alone, or replace if asked."""
    plan = ImportPlan()
    existing, titles = local.records, titles_of(incoming, local)
    # A signature covers exact bytes, so a copy that only differs in its save date matters
    # when an incoming statement is about that copy.
    signed = {
        sha
        for content in incoming.signatures.values()
        for sha in signing.read_statement(content).records.values()
    }
    for record_id, record in incoming.records.items():
        if record_id not in existing:
            plan.new.append(record_id)
            continue
        mine = existing[record_id]
        if _content(record) != _content(mine):
            plan.changed.append(_change(mine, record, titles))
        elif record != mine and hashlib.sha256(store.dump_record(record)).hexdigest() in signed:
            change = _change(mine, record, titles)
            change.fields = [("Saved (the signatures are for this copy)", mine.updated,
                              record.updated)]
            plan.changed.append(change)
        else:
            plan.same.append(record_id)
    plan.signatures = sorted(incoming.signatures.keys() - local.signatures.keys())
    info = local.info
    blank = not (existing or local.errors or info.title or info.licence or info.note)
    plan.take_info = blank and incoming.info != info
    return plan


def _check_writes(
    root: Path, local: Collection, writes: list[Record], signatures: list[str]
) -> None:
    """Everything that could stop a write part way is looked for before the first one."""
    for name in signatures:
        for folder in (root / name).parents[:2]:
            if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
                raise ImportRefused(f"{folder.name} is not a plain folder; nothing was imported.")
    merged = local.records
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
    after = {i: r for i, r in merged.items() if isinstance(r, Inquiry)}
    if circle := checks.new_circle(local.inquiries, after):
        citing, cited = (after[i].title for i in circle)
        raise store.CycleError(f"Not imported: “{citing}” and “{cited}” would cite each other.")


def apply_import(
    root: Path, incoming: Collection, plan: ImportPlan, replace: set[str]
) -> list[str]:
    """Write the new records, the changed ones named in replace, and the new statements.

    Returns the ids of the records written.

    plan is what the user was shown; if the collection no longer matches it, nothing happens.
    """
    with store.locked(root):
        local = load_local(root)
        if plan_import(local, incoming) != plan:
            raise PlanChanged("The collection changed since the preview; nothing was imported.")
        chosen = [change.id for change in plan.changed if change.id in replace]
        writes = [incoming.records[record_id] for record_id in [*plan.new, *chosen]]
        _check_writes(root, local, writes, plan.signatures)
        for record in writes:
            store.write_record(root, record)  # keeps the sender's revision
        if plan.take_info:
            store.write_info(root, incoming.info)
        for name in plan.signatures:
            store._write(root / name, incoming.signatures[name])
    return [record.id for record in writes]
