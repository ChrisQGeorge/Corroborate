import time

import pytest

from corroborate import model, store

DOC = "doc-0123456789abcdef"
ONE = "inq-1111111111111111"
TWO = "inq-2222222222222222"


@pytest.fixture
def root(tmp_path):
    store.init_collection(tmp_path / "a", "Test")
    return tmp_path / "a"


def test_broken_files_are_listed_and_never_overwritten(root):
    bad = {
        f"documents/{DOC}.toml": b"not = [toml",
        "documents/not-an-id.toml": b"",
        "documents/doc-aaaaaaaaaaaaaaaa.toml": f'id = "{DOC}"\ntitle = "t"'.encode(),
        "documents/doc-bbbbbbbbbbbbbbbb.toml": b"#" * (model.MAX_FILE_BYTES + 1),
        "inquiries/inq-cccccccccccccccc.toml": b"a = " + b"[" * 100_000,
        "inquiries/inq-dddddddddddddddd.toml": b"\xff\xfe",
        "inquiries/inq-eeeeeeeeeeeeeeee.toml": b'link = "javascript:x"',
    }
    for name, data in bad.items():
        (root / name).write_bytes(data)
    (root / "documents" / "notes.txt").write_text("ignored", encoding="utf-8")
    collection = store.load_collection(root)
    assert sorted(e.file for e in collection.errors) == sorted(bad)
    assert not collection.documents and not collection.inquiries


@pytest.mark.parametrize("start", ["", "[", "x = {", '"'])
def test_a_very_deep_key_is_refused_quickly(start):
    data = (start + "a." * 400_000).encode()
    began = time.monotonic()
    with pytest.raises(ValueError):
        store.parse_record("documents", data)
    assert time.monotonic() - began < 2


def test_windows_line_endings_and_byte_order_mark_are_accepted():
    data = f'\ufeffid = "{DOC}"\r\ntitle = "t"\r\n'.encode()
    assert store.parse_record("documents", data).title == "t"


def test_ids_are_checked_before_they_become_paths(root):
    for bad in ["../x", DOC + "/..", DOC + "\n", "collection"]:
        with pytest.raises(ValueError):
            store.record_path(root, bad)


@pytest.mark.parametrize("info", ["format = 2\nnew_key = 1", "format = 0", "bad ="])
def test_unusable_collection_file(root, info):
    (root / "collection.toml").write_text(info, encoding="utf-8")
    with pytest.raises(store.StoreError, match="collection.toml"):
        store.load_collection(root)


def test_only_new_or_empty_folders_are_used(root, tmp_path):
    store.init_collection(root, "other")
    assert store.load_collection(root).info.title == "Test"
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "file").write_text("x", encoding="utf-8")
    with pytest.raises(store.StoreError):
        store.init_collection(tmp_path / "full")
