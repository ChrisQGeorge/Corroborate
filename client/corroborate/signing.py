"""Keys and signed statements. Ed25519 from the `cryptography` package; nothing home-made.

A statement is a short text file. Its signature covers every line before the `signature`
line: the format version, what kind of statement it is, and the exact files it is about.
"""

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .model import DOCUMENT_ID, INQUIRY_ID, MAX_FILE_BYTES

KINDS = ("submit", "approve", "send-back")
MIN_PASSPHRASE = 8
# bcrypt rounds: about half a second for each guess at the passphrase of a copied key file.
KDF_ROUNDS = 50

_PATH = rf"(?:documents/{DOCUMENT_ID}|inquiries/{INQUIRY_ID})\.toml"
_STATEMENT = re.compile(
    rf"(?P<signed>corroborate-statement 1\n"
    rf"kind (?P<kind>submit|approve|send-back)\n"
    rf"inquiry (?P<inquiry>{INQUIRY_ID})\n"
    rf"submission (?P<submission>-|[0-9a-f]{{64}})\n"
    rf"(?P<records>(?:record {_PATH} [0-9a-f]{{64}}\n)+)"
    rf"key (?P<key>[0-9a-f]{{64}})\n)"
    rf"signature (?P<signature>[0-9a-f]{{128}})\n"
)


@dataclass
class Statement:
    kind: str
    inquiry: str
    submission: str  # the id of the submit statement decided on; "-" in a submit
    records: dict[str, str]  # path inside the collection -> SHA-256 of the file
    key: str  # the signer's public key, hex
    data: bytes = field(default=b"", compare=False)  # the whole file, when read from one


def default_key() -> Path:
    return Path.home() / ".corroborate" / "key.pem"


def public_hex(private: Ed25519PrivateKey) -> str:
    return private.public_key().public_bytes_raw().hex()


def create_key(path: Path, passphrase: str) -> str:
    """Write a new private key, encrypted, and return its public key. Never overwrites."""
    if len(passphrase) < MIN_PASSPHRASE:
        raise ValueError(f"The passphrase needs at least {MIN_PASSPHRASE} characters.")
    if any((folder / "collection.toml").exists() for folder in path.resolve().parents):
        raise ValueError("Keep the key outside any collection, so that it is never shared.")
    private = Ed25519PrivateKey.generate()
    builder = serialization.PrivateFormat.OpenSSH.encryption_builder().kdf_rounds(KDF_ROUNDS)
    pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        builder.build(passphrase.encode("utf-8")),
    )
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # O_EXCL fails if anything is already there. On Windows it would still follow a link.
    if path.is_symlink():
        raise FileExistsError(f"{path} is a link.")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(pem)
    return public_hex(private)


def load_key(path: Path, passphrase: str) -> Ed25519PrivateKey:
    """OSError if there is no readable file; ValueError if it cannot be opened with this."""
    with path.open("rb") as file:
        pem = file.read(10_000)
    if b"BEGIN OPENSSH PRIVATE KEY" not in pem:
        raise ValueError("That is not a key made by corroborate keygen.")
    try:  # a key without a passphrase is refused too (TypeError)
        private = serialization.load_ssh_private_key(pem, passphrase.encode("utf-8"))
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError("Wrong passphrase.") from None
    if not isinstance(private, Ed25519PrivateKey):
        raise ValueError("That is not an Ed25519 key.")
    return private


def record_lines(records: dict[str, str]) -> str:
    return "".join(f"record {path} {records[path]}\n" for path in sorted(records))


def _signed_part(statement: Statement) -> bytes:
    return (
        f"corroborate-statement 1\n"
        f"kind {statement.kind}\n"
        f"inquiry {statement.inquiry}\n"
        f"submission {statement.submission}\n"
        f"{record_lines(statement.records)}"
        f"key {statement.key}\n"
    ).encode("ascii")


def sign(statement: Statement, private: Ed25519PrivateKey) -> bytes:
    """The contents of the statement's file. statement.key must be the public half of private."""
    signed = _signed_part(statement)
    data = signed + f"signature {private.sign(signed).hex()}\n".encode("ascii")
    read_statement(data)  # never write a file that would not be accepted
    return data


def read_statement(data: bytes) -> Statement:
    """A statement whose signature is good. Anything else is a ValueError."""
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("the statement is too large")
    match = _STATEMENT.fullmatch(data.decode("ascii"))
    if not match:
        raise ValueError("not a statement")
    pairs = [line.split(" ")[1:] for line in match["records"].splitlines()]
    paths = [path for path, _ in pairs]
    if paths != sorted(set(paths)) or f"inquiries/{match['inquiry']}.toml" not in paths:
        raise ValueError("the record lines are not in order, or leave out the inquiry")
    if (match["kind"] == "submit") != (match["submission"] == "-"):
        raise ValueError("only a submit statement has no submission")
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(match["key"]))
    try:
        public.verify(bytes.fromhex(match["signature"]), match["signed"].encode("ascii"))
    except InvalidSignature:
        raise ValueError("the signature is wrong") from None
    fields = (match["kind"], match["inquiry"], match["submission"], dict(pairs), match["key"])
    return Statement(*fields, data=data)


def submission_id(statement: Statement) -> str:
    return hashlib.sha256(_signed_part(statement)).hexdigest()


def file_name(data: bytes) -> str:
    return f"{hashlib.sha256(data).hexdigest()}.sig"
