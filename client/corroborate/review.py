"""What a public site may show: the site's own trust list, and what is published."""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, Field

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


def publication(root: Path, collection: Collection, trust: Trust) -> Publication:
    """Nothing can be approved yet, so nothing is published."""
    return Publication()
