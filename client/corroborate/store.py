"""The collection folder: reading it, and writing it back safely.

Anything in the folder may have been written by someone else. A file that cannot be
trusted is listed as a problem and left alone; it never stops the others loading.
"""

import os
import re
import tempfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import tomli_w
from pydantic import ValidationError

from . import checks, model
from .model import Collection, CollectionInfo, Document, Inquiry, LoadError, Record

SAMPLE = Path(__file__).parent / "sample"
KINDS = {"documents": (model.DOCUMENT_ID, Document), "inquiries": (model.INQUIRY_ID, Inquiry)}
MAX_RECORDS = model.MAX_FILES - 1  # collection.toml is the other file, as counted in a zip

# tomllib takes quadratic time on a very long dotted key (a.a.a.a...), so one that the
# format could never use is refused first. A key can only start where this looks.
_KEY_PART = r"""(?:[A-Za-z0-9_-]+|"(?:\\.|[^"\\\n])*"|'[^'\n]*')"""
_DEEP_KEY = re.compile(rf"(?:^|[\[{{,])[ \t]*(?:{_KEY_PART}[ \t]*\.[ \t]*){{32}}", re.MULTILINE)


class StoreError(Exception):
    """str() is safe to show to the user."""


class StaleError(StoreError):
    """The file changed on disk since the record was opened."""


class CycleError(StoreError):
    """Saving would make inquiries cite each other in a circle."""


def parse_record(
    kind: Literal["collection", "documents", "inquiries"], data: bytes
) -> CollectionInfo | Record:
    """Check one file's contents. Raises ValueError."""
    if len(data) > model.MAX_FILE_BYTES:
        raise ValueError("file is too large")
    text = data.decode("utf-8-sig").replace("\r\n", "\n")  # Windows editors add both
    if _DEEP_KEY.search(text):
        raise ValueError("a key is nested too deeply")
    try:
        values = tomllib.loads(text)
    except RecursionError:
        raise ValueError("values are nested too deeply") from None
    if kind != "collection":
        return KINDS[kind][1].model_validate(values)
    version = values.get("format", model.FORMAT_VERSION)
    if isinstance(version, int) and version > model.FORMAT_VERSION:
        raise ValueError("made by a newer version of Corroborate; please update")
    if version != model.FORMAT_VERSION:
        raise ValueError("unknown format number")
    return CollectionInfo.model_validate(values)


def dump_record(record: CollectionInfo | Record) -> bytes:
    values = record.model_dump(exclude_none=True)
    return tomli_w.dumps(values, multiline_strings=True).encode("utf-8")


def _reason(error: Exception) -> str:
    if isinstance(error, ValidationError):
        first = error.errors()[0]
        field = ".".join(str(part) for part in first["loc"])
        return f"{field}: {first['msg']}".lstrip(": ")[:200]
    if isinstance(error, OSError):
        return "could not be read"
    return str(error)[:200]


def _read(path: Path) -> bytes:
    # Links could point anywhere, and reading a pipe or device would never finish.
    if path.is_symlink() or not path.is_file():
        raise ValueError("not an ordinary file")
    with path.open("rb") as file:
        return file.read(model.MAX_FILE_BYTES + 1)


def load_collection(root: Path) -> Collection:
    """Raises StoreError only if collection.toml is unusable; other bad files go in errors."""
    try:
        collection = Collection(info=parse_record("collection", _read(root / "collection.toml")))
    except (OSError, ValueError) as error:
        message = f"Cannot open this collection. collection.toml: {_reason(error)}"
        raise StoreError(message) from None
    count = total = 0
    for folder, (pattern, _) in KINDS.items():
        directory = root / folder
        if directory.is_symlink():
            collection.errors.append(LoadError(file=folder, message="is a link, so it is ignored"))
            continue
        for path in sorted(directory.glob("*.toml")):
            if path.is_symlink() or not path.is_file():
                continue
            # A file name need not be valid text, but the message has to be.
            shown = f"{folder}/{path.name.encode('utf-8', 'replace').decode('utf-8')}"
            count += 1
            try:
                if not re.fullmatch(pattern, path.stem):
                    raise ValueError("the file name is not a record id")
                data = _read(path)
                total += len(data)
                if count > MAX_RECORDS or total > model.MAX_TOTAL_BYTES:
                    message = "the collection is over its size limit; the rest was not loaded"
                    collection.errors.append(LoadError(file=shown, message=message))
                    return collection
                record = parse_record(folder, data)
                if record.id != path.stem:
                    raise ValueError("the id inside does not match the file name")
                getattr(collection, folder)[record.id] = record
            except (OSError, ValueError) as error:
                collection.errors.append(LoadError(file=shown, message=_reason(error)))
    return collection


def record_path(root: Path, record_id: str) -> Path:
    for folder, (pattern, _) in KINDS.items():
        if re.fullmatch(pattern, record_id):
            return root / folder / f"{record_id}.toml"
    raise ValueError("not a record id")


def _write(path: Path, data: bytes) -> None:
    """Replace the file in one step, so a crash leaves the old one or the new one."""
    if path.parent.is_symlink():
        raise StoreError(f"{path.parent.name} is a link; refusing to write through it.")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)  # already gone if the replace worked
    except OSError as error:
        raise StoreError(f"Could not write {path.name}: {error.strerror}") from None


def write_record(root: Path, record: Record) -> None:
    """Write a record exactly as given."""
    path = record_path(root, record.id)
    data = dump_record(record)
    if len(data) > model.MAX_FILE_BYTES:
        raise StoreError("This record is too large to save.")
    parse_record(path.parent.name, data)  # never write a file that could not be loaded
    _write(path, data)


def save_record(root: Path, record: Record) -> Record:
    """Save an edit, if nothing else changed the file first. Returns the saved copy."""
    collection = load_collection(root)
    path = record_path(root, record.id)
    on_disk = 0  # a record that has never been saved
    if path.exists() or path.is_symlink():
        try:
            on_disk = parse_record(path.parent.name, _read(path)).revision
        except (OSError, ValueError):
            raise StaleError("The file on disk is damaged; it was not overwritten.") from None
    elif len(collection.documents) + len(collection.inquiries) >= MAX_RECORDS:
        raise StoreError("The collection is full.")
    if record.revision != on_disk:
        raise StaleError("This changed since you opened it. Reload the page and try again.")
    if isinstance(record, Inquiry):
        merged = {**collection.inquiries, record.id: record}
        cycle = checks.find_cycle(merged)
        if cycle:
            names = ", ".join(f"“{merged[i].title}”" for i in cycle)
            raise CycleError(f"Not saved: these inquiries would cite each other: {names}")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    saved = record.model_copy(update={"revision": on_disk + 1, "updated": now})
    write_record(root, saved)
    return saved


def init_collection(root: Path, title: str = "") -> None:
    if (root / "collection.toml").exists():
        return
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise StoreError("That folder is not empty and is not a Corroborate collection.")
    for folder in KINDS:
        (root / folder).mkdir(parents=True, exist_ok=True)
    _write(root / "collection.toml", dump_record(CollectionInfo(title=title)))


def copy_sample(root: Path) -> None:
    """Put the sample collection in a new or empty folder."""
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise StoreError("The sample needs a new or empty folder.")
    for source in [SAMPLE / "collection.toml", *SAMPLE.glob("*/*.toml")]:
        _write(root / source.relative_to(SAMPLE), source.read_bytes())
