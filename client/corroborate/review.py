"""What a public site may show: the site's own trust list, and what is published."""

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, Field

from . import checks, signing, store
from .model import Collection, Short, Strict, Title
from .store import StoreError, explain

def _public_key(text: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", text):
        raise ValueError("a public key is 64 lower-case hex characters")
    return text


class TrustedKey(Strict):
    public: Annotated[str, AfterValidator(_public_key)]
    label: Short = ""  # a private note, never published


class Trust(Strict):
    """trust.toml: kept by whoever runs the site. It is never part of a collection."""

    format: Literal[1]
    title: Title
    licence: Title
    key: list[TrustedKey] = Field(default_factory=list)


def load_trust(path: Path, root: Path) -> Trust:
    """root is the collection: a list inside it could have been written by anyone."""
    try:
        if path.resolve().is_relative_to(root.resolve()):
            raise StoreError("The trust list must not be inside the collection.")
        return Trust.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except OSError as error:
        raise StoreError(f"Could not read the trust list {path}: {error.strerror}") from None
    except ValueError as error:  # bad TOML, bad text or a bad value
        errors = getattr(error, "errors", None)
        reason = explain(errors()[0]) if errors else str(error)
        raise StoreError(f"Trust list {path}: {reason[:300]}") from None


@dataclass
class Publication:
    # Inquiry id to the public keys that approved it. Only these inquiries are published.
    approvers: dict[str, list[str]] = field(default_factory=dict)
    # Signed statements that go in the download: name in the zip to contents.
    statements: dict[str, bytes] = field(default_factory=dict)


def reviewed(
    root: Path, collection: Collection, inquiry_id: str, hashes: dict[str, str] | None = None
) -> dict[str, str]:
    """What a signature on this inquiry covers: its file and every cited one, at any depth.

    Path inside the collection to SHA-256. A file counts only in the exact form the app saves,
    so that the bytes approved are the bytes published. hashes remembers files already checked.
    """
    hashes = {} if hashes is None else hashes
    documents, inquiries = checks.rests_on(collection, inquiry_id)
    cited = {e.target for i in inquiries for e in collection.inquiries[i].exhibits}
    if missing := sorted(cited - collection.records.keys()):
        raise StoreError(f"Cited but missing or damaged: {', '.join(missing)}")
    covered = {}
    for record_id in documents | inquiries:
        path = store.record_path(root, record_id)
        name = path.relative_to(root).as_posix()
        if name not in hashes:
            saved = store.dump_record(collection.records[record_id])
            try:
                same = store._read(path) == saved
            except (OSError, ValueError):
                same = False
            if not same:
                raise StoreError(f"{name} is not as the app saves it: open it and save it once.")
            hashes[name] = hashlib.sha256(saved).hexdigest()
        covered[name] = hashes[name]
    return covered


def digest(records: dict[str, str]) -> str:
    """One hash for what was shown, to notice a change before signing."""
    return hashlib.sha256(signing.record_lines(records).encode()).hexdigest()


def covers(collection: Collection, kind: str, records: dict[str, str]) -> dict[str, str]:
    """What a statement of this kind says about reviewed() records.

    A submit or approval covers the exact files. A send-back covers their content without
    the save number and date, so saving again with nothing changed cannot shake it off.
    """
    if kind != "send-back":
        return records
    content = {}
    for name in records:
        record = collection.records[Path(name).stem]
        unsaved = record.model_copy(update={"revision": 0, "updated": ""})
        content[name] = hashlib.sha256(store.dump_record(unsaved)).hexdigest()
    return content


def sent_back(collection: Collection, records: dict[str, str], found: dict) -> set[str]:
    """The keys that sent back this content, trusted or not."""
    content = covers(collection, "send-back", records)
    return {s.key for s in found.values() if s.kind == "send-back" and s.records == content}


def statements(root: Path, inquiry_id: str) -> tuple[dict[str, signing.Statement], list[str]]:
    """An inquiry's good statements by their path in the collection, and the files that are bad."""
    folder = root / "signatures" / inquiry_id
    if folder.parent.is_symlink() or folder.is_symlink():
        return {}, [f"signatures/{inquiry_id} is a link"]
    if not folder.exists():
        return {}, []
    if not folder.is_dir():
        return {}, [f"signatures/{inquiry_id} is not a folder"]
    good, bad = {}, []
    for path in sorted(folder.iterdir()):
        if path.name == ".DS_Store":  # macOS leaves these in any folder it has shown
            continue
        name = f"signatures/{inquiry_id}/{path.name}"
        try:
            data = store._read(path)
            statement = signing.read_statement(data)
            if path.name != signing.file_name(data) or statement.inquiry != inquiry_id:
                raise ValueError("misplaced")
            good[name] = statement
        except (OSError, ValueError):
            bad.append(ascii(name))  # a file name can hold terminal control codes
    return good, bad


def _submissions(found: dict[str, signing.Statement]) -> dict[str, signing.Statement]:
    return {signing.submission_id(s): s for s in found.values() if s.kind == "submit"}


def add_statement(
    root: Path,
    kind: str,
    inquiry_id: str,
    private,
    submission: str | None = None,
    expect: str | None = None,
) -> str:
    """Sign the inquiry as it is now and return the new file's path in the collection.

    expect is digest() of what the signer was shown. Nothing is signed if it has changed.
    """
    with store.locked(root):
        collection = store.load_collection(root)
        if inquiry_id not in collection.inquiries:
            raise StoreError("There is no such inquiry.")
        records = reviewed(root, collection, inquiry_id)
        if expect is not None and expect != digest(records):
            raise store.StaleError("It changed since it was shown, so nothing was signed.")
        key = signing.public_hex(private)
        if kind == "submit":
            submission = "-"
        else:
            submits = _submissions(statements(root, inquiry_id)[0])
            current = sorted(i for i, s in submits.items() if s.records == records)
            if not current:
                raise StoreError("Nobody has submitted this exact content yet.")
            if submission is None and len(current) > 1:
                choices = ", ".join(f"{i} (from key {submits[i].key[:16]})" for i in current)
                raise StoreError(f"Choose a submission: {choices}")
            submission = submission or current[0]
            if submission not in current:
                raise StoreError("That is not a submission of the current content.")
            if kind == "approve" and key in {s.key for s in submits.values()}:
                raise StoreError("This key submitted the inquiry, so it cannot approve it.")
        covered = covers(collection, kind, records)
        statement = signing.Statement(kind, inquiry_id, submission, covered, key)
        data = signing.sign(statement, private)
        name = f"signatures/{inquiry_id}/{signing.file_name(data)}"
        if (root / "signatures").is_symlink():
            raise StoreError("signatures is a link; refusing to write through it.")
        if not (root / name).exists():  # the name is the content's hash: never overwritten
            store._write(root / name, data)
        return name


def publication(root: Path, collection: Collection, trust: Trust) -> Publication:
    """Statements are not counted yet, so nothing is published."""
    return Publication()
