"""The collection folder: reading it, and writing it back safely.

Anything in the folder may have been written by someone else. A file that cannot be
trusted is listed as a problem and left alone; it never stops the others loading.
"""

import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Literal

import tomli_w
from pydantic import ValidationError

from . import model
from .model import Collection, CollectionInfo, Document, Inquiry, LoadError, Record

# Folder names, which are also the names of the Collection fields that hold their records.
KINDS = {"documents": (model.DOCUMENT_ID, Document), "inquiries": (model.INQUIRY_ID, Inquiry)}
MAX_RECORDS = model.MAX_FILES - 1  # collection.toml is the other file, as counted in a zip

# tomllib takes quadratic time on a very long dotted key (a.a.a.a...), so one the format
# could never use is refused first. Strings and comments are blanked before looking, so that
# ordinary text is never taken for a key. No alternative may fail once it has started, or it
# would be retried further on and the blanking itself would take quadratic time. So an unclosed
# string runs on to where it stops being one, including past a lone backslash at the end.
_STRINGS = re.compile(
    r'''("{3}(?:\\.|[^\\])*?(?:"{3,5}|\\?\Z)|'{3}.*?(?:'{3,5}|\Z)'''
    r'''|"(?:\\[^\n]|[^"\\\n])*"?|'[^'\n]*'?)|#[^\n]*''',
    re.DOTALL,
)
# 32 dotted parts, starting where a key can: a line start, "[", "{" or ",".
_PART = r'(?:[A-Za-z0-9_-]+|"")[ \t]*\.[ \t]*'
_DEEP_KEY = re.compile(rf"(?:^|[\[{{,])[ \t]*(?:{_PART}){{32}}", re.MULTILINE)


class StoreError(Exception):
    """str() is safe to show to the user."""


def parse_record(
    kind: Literal["collection", "documents", "inquiries"], data: bytes
) -> CollectionInfo | Record:
    """Check one file's contents. Raises ValueError."""
    if len(data) > model.MAX_FILE_BYTES:
        raise ValueError("file is too large")
    text = data.decode("utf-8-sig").replace("\r\n", "\n")  # Windows editors add both
    if _DEEP_KEY.search(_STRINGS.sub(lambda m: '""' if m[1] else "", text)):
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


def explain(fault: dict, names: dict[str, str] | None = None) -> str:
    """One validation fault in plain words. names swaps field names for the form's labels."""
    field = ".".join(str(part) for part in fault["loc"])
    field = (names or {}).get(field, field)
    message = fault["msg"].removeprefix("Value error, ")
    if fault["type"] in ("string_too_short", "too_short"):
        message = "cannot be empty"
    return f"{field}: {message}" if field else message


def _reason(error: Exception) -> str:
    if isinstance(error, ValidationError):
        return explain(error.errors()[0])[:200]
    if isinstance(error, OSError):
        return "could not be read"
    return str(error)[:200]


def _read(path: Path) -> bytes:
    # Links could point anywhere, and reading a pipe or device would never finish.
    if path.is_symlink() or not path.is_file():
        raise ValueError("not an ordinary file")
    with path.open("rb") as file:
        return file.read(model.MAX_FILE_BYTES + 1)


def _load_record(path: Path, folder: str, data: bytes) -> Record:
    record = parse_record(folder, data)
    if record.id != path.stem:
        raise ValueError("the id inside does not match the file name")
    return record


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
                getattr(collection, folder)[path.stem] = _load_record(path, folder, data)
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


def write_info(root: Path, info: CollectionInfo) -> None:
    _write(root / "collection.toml", dump_record(info))


def _is_empty_or_missing(root: Path) -> bool:
    return not root.exists() or (root.is_dir() and not any(root.iterdir()))


def init_collection(root: Path, title: str = "") -> None:
    if (root / "collection.toml").exists():
        return
    if not _is_empty_or_missing(root):
        raise StoreError("That folder is not empty and is not a Corroborate collection.")
    for folder in KINDS:
        (root / folder).mkdir(parents=True, exist_ok=True)
    write_info(root, CollectionInfo(title=title))
