import os
import stat

import pytest
from cryptography.hazmat.primitives import serialization

from corroborate import signing

PASS = "correct horse"
DOC, INQ = "documents/doc-0123456789abcdef.toml", "inquiries/inq-1111111111111111.toml"


@pytest.fixture(scope="module")
def key(tmp_path_factory):
    path = tmp_path_factory.mktemp("keys") / "key.pem"
    signing.create_key(path, PASS)
    return path


@pytest.fixture(scope="module")
def private(key):
    return signing.load_key(key, PASS)


def statement(private, kind="approve", **fields):
    values = {
        "submission": "-" if kind == "submit" else "a" * 64,
        "records": {INQ: "b" * 64, DOC: "c" * 64},
        "key": signing.public_hex(private),
        **fields,
    }
    return signing.Statement(kind, "inq-1111111111111111", **values)


def test_key_is_encrypted_private_and_never_overwritten(key, private, tmp_path):
    pem = key.read_bytes()
    assert pem.startswith(b"-----BEGIN OPENSSH PRIVATE KEY-----")
    if os.name != "nt":  # Windows has no such permissions; the README says so
        assert stat.S_IMODE(key.stat().st_mode) == 0o600
    with pytest.raises(ValueError, match="Wrong passphrase"):
        signing.load_key(key, "correct horsf")
    with pytest.raises(FileExistsError):
        signing.create_key(key, PASS)
    assert key.read_bytes() == pem
    with pytest.raises(ValueError, match="at least 8"):
        signing.create_key(tmp_path / "short.pem", "1234567")
    assert not (tmp_path / "short.pem").exists()


def test_a_key_without_a_passphrase_is_refused(private, tmp_path):
    path = tmp_path / "plain.pem"
    path.write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.OpenSSH,
            serialization.NoEncryption(),
        )
    )
    with pytest.raises(ValueError):
        signing.load_key(path, PASS)


def test_key_is_refused_inside_a_collection_or_through_a_link(tmp_path):
    (tmp_path / "collection.toml").write_text("")
    with pytest.raises(ValueError, match="outside any collection"):
        signing.create_key(tmp_path / "deep" / "key.pem", PASS)
    assert not (tmp_path / "deep").exists()
    (tmp_path / "collection.toml").unlink()
    (tmp_path / "link.pem").symlink_to(tmp_path / "target")
    with pytest.raises(FileExistsError):
        signing.create_key(tmp_path / "link.pem", PASS)
    assert not (tmp_path / "target").exists()


@pytest.mark.parametrize("kind", signing.KINDS)
def test_statement_round_trip(private, kind):
    data = signing.sign(statement(private, kind), private)
    assert signing.read_statement(data) == statement(private, kind)


@pytest.mark.parametrize(
    "old, new",
    [
        (b"statement 1", b"statement 2"),
        (b"kind approve", b"kind send-back"),
        (b"submission " + b"a" * 64, b"submission " + b"d" * 64),
        (b"b" * 64, b"d" * 64),
        (b"c" * 64, b"d" * 64),
        (b"doc-0123456789abcdef", b"doc-fedcba9876543210"),
        (b"signature ", b"signature 00"),
        (b"\n", b"\r\n"),
    ],
)
def test_any_change_makes_a_statement_invalid(private, old, new):
    data = signing.sign(statement(private), private)
    assert old in data
    with pytest.raises(ValueError):
        signing.read_statement(data.replace(old, new, 1))


def test_a_signature_from_another_key_is_invalid(private, tmp_path):
    signing.create_key(tmp_path / "other.pem", PASS)
    other = signing.load_key(tmp_path / "other.pem", PASS)
    with pytest.raises(ValueError, match="signature is wrong"):
        signing.sign(statement(private), other)


def test_malformed_statements_are_not_signed(private):
    for bad in (
        statement(private, records={DOC: "c" * 64}),  # leaves out the inquiry
        statement(private, "submit", submission="a" * 64),
        statement(private, submission="-"),
    ):
        with pytest.raises(ValueError):
            signing.sign(bad, private)
