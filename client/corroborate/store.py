"""The collection folder: reading it, and writing it back safely.

Anything in the folder may have been written by someone else. A file that cannot be
trusted is listed as a problem and left alone; it never stops the others loading.
"""

import contextlib
import hashlib
import os
import re
import sys
import tempfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import tomli_w
from pydantic import ValidationError

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

from . import checks, model
from .model import Collection, CollectionInfo, Document, Inquiry, LoadError, Record

SAMPLE = Path(__file__).parent / "sample"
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
    # A field name comes from the file. A line break in it could forge a line in the terminal.
    return (f"{field}: {message}" if field else message).replace("\n", "\\n")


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


@contextlib.contextmanager
def locked(root: Path):
    """Only one writer at a time, also across two running copies of the app."""
    path = root / ".lock"
    if path.is_symlink():
        raise StoreError(".lock is a link; refusing to open it.")
    try:
        file = path.open("a+b")
    except OSError as error:
        raise StoreError(f"Could not lock the collection: {error.strerror}") from None
    with file:  # closing the file releases the lock
        if sys.platform == "win32":
            file.seek(0)
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)  # gives up after 10 seconds
            except OSError:
                raise StoreError("Another copy of Corroborate is writing. Try again.") from None
            try:
                yield
            finally:
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield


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
    # Never write a file that could not be loaded. Appending to a model's list skips its
    # checks, so this is also where list limits and duplicate ids are caught.
    try:
        parse_record(path.parent.name, data)
    except ValueError as error:
        raise StoreError(f"Not saved: {_reason(error)}") from None
    _write(path, data)


def write_info(root: Path, info: CollectionInfo) -> None:
    _write(root / "collection.toml", dump_record(info))


def version_of(record: Record) -> str:
    """Changes whenever the content does. A form carries it, to notice that the file moved on."""
    return hashlib.sha256(dump_record(record)).hexdigest()


def _on_disk(path: Path, version: str | None) -> Record | None:
    """The record in the file now, or None. StaleError if it is not what the page showed."""
    record = None
    if path.exists() or path.is_symlink():
        try:
            record = parse_record(path.parent.name, _read(path))
        except (OSError, ValueError):
            raise StaleError("The file on disk is damaged; it was not overwritten.") from None
    if version is not None and (record is None or version_of(record) != version):
        raise StaleError(
            "This changed on disk after the page was opened, so nothing was saved. "
            "Go back and copy anything you typed, then reload the page."
        )
    return record


def save_record(root: Path, record: Record, version: str | None = None) -> Record:
    """Save an edit, if nothing else changed the file first. Returns the saved copy.

    version is version_of() the record the edit started from. It also catches hand edits and
    imports, which need not change the revision number.
    """
    with locked(root):
        collection = load_collection(root)
        path = record_path(root, record.id)
        old = _on_disk(path, version)
        if old is None and len(collection.records) >= MAX_RECORDS:
            raise StoreError("The collection is full.")
        revision = old.revision if old else 0
        if record.revision != revision:
            raise StaleError("This changed since you opened it. Reload the page and try again.")
        if isinstance(record, Inquiry):
            after = {**collection.inquiries, record.id: record}
            if circle := checks.new_circle(collection.inquiries, after):
                citing, cited = (after[i].title for i in circle)
                raise CycleError(
                    f"Not saved: “{citing}” cannot cite “{cited}”. "
                    "They would cite each other in a circle."
                )
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        saved = record.model_copy(update={"revision": revision + 1, "updated": now})
        write_record(root, saved)
    return saved


def delete_record(root: Path, record_id: str, version: str) -> None:
    """Remove a record that nothing cites."""
    with locked(root):
        collection = load_collection(root)
        if citing := checks.cited_by(collection, record_id):
            names = ", ".join(f"“{collection.inquiries[i].title}”" for i in citing)
            raise StoreError(f"Not deleted: cited by {names}. Remove that exhibit first.")
        path = record_path(root, record_id)
        _on_disk(path, version)
        try:
            path.unlink()
        except OSError as error:
            raise StoreError(f"Could not delete {path.name}: {error.strerror}") from None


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


def copy_sample(root: Path) -> None:
    """Put the sample collection in a new or empty folder."""
    if not _is_empty_or_missing(root):
        raise StoreError("The sample needs a new or empty folder.")
    # collection.toml last: a copy cut short is then not mistaken for a whole collection.
    for source in [*SAMPLE.glob("*/*.toml"), SAMPLE / "collection.toml"]:
        _write(root / source.relative_to(SAMPLE), source.read_bytes())
