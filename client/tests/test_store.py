import os
import time

import pytest

from corroborate import model, store
from corroborate.model import Document, Exhibit, Inquiry, Line, When

DOC = "doc-0123456789abcdef"
ONE = "inq-1111111111111111"
TWO = "inq-2222222222222222"


@pytest.fixture
def root(tmp_path):
    store.init_collection(tmp_path / "a", "Test")
    return tmp_path / "a"


def test_saved_records_load_back_unchanged(root):
    awkward = 'No\n"""\nends with a backslash \\\n\ttab'
    saved = store.save_record(root, Document(id=DOC, title="No", notes=awkward))
    inquiry = store.save_record(
        root,
        Inquiry(
            id=ONE,
            title="Why?",
            when=When(start="2006"),
            exhibits=[Exhibit(letter="A", target=DOC)],
            lines=[Line(id="ln-00000000", question="q", exhibits=["A"])],
        ),
    )
    collection = store.load_collection(root)
    assert (collection.documents[DOC], collection.inquiries[ONE]) == (saved, inquiry)
    assert saved.revision == 1 and saved.updated and not collection.errors
    assert store.save_record(root, saved).revision == 2
    assert not list(root.rglob("*.tmp"))


def test_stale_save_is_refused(root):
    old = store.save_record(root, Document(id=DOC, title="first"))
    store.save_record(root, old.model_copy(update={"title": "second"}))
    for stale in [old, Document(id=DOC, title="new")]:
        with pytest.raises(store.StaleError):
            store.save_record(root, stale)
    assert store.load_collection(root).documents[DOC].title == "second"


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
    with pytest.raises(store.StaleError):
        store.save_record(root, Document(id=DOC, title="t"))
    assert (root / f"documents/{DOC}.toml").read_bytes() == bad[f"documents/{DOC}.toml"]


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


@pytest.mark.skipif(os.name == "nt", reason="making links needs extra rights on Windows")
def test_links_are_not_followed(root, tmp_path):
    outside = tmp_path / "outside.toml"
    outside.write_text(f'id = "{DOC}"\ntitle = "t"', encoding="utf-8")
    (root / "documents" / f"{DOC}.toml").symlink_to(outside)
    assert not store.load_collection(root).documents
    with pytest.raises(store.StaleError):
        store.save_record(root, Document(id=DOC, title="new"))
    (root / "inquiries").rmdir()
    (root / "inquiries").symlink_to(tmp_path)
    with pytest.raises(store.StoreError):
        store.write_record(root, Inquiry(id=ONE, title="t"))
    assert not (tmp_path / f"{ONE}.toml").exists()


def test_ids_are_checked_before_they_become_paths(root):
    for bad in ["../x", DOC + "/..", DOC + "\n", "collection"]:
        with pytest.raises(ValueError):
            store.record_path(root, bad)


def test_circular_citation_is_refused(root):
    one = store.save_record(root, Inquiry(id=ONE, title="one"))
    store.save_record(
        root, Inquiry(id=TWO, title="two", exhibits=[Exhibit(letter="A", target=ONE)])
    )
    one.exhibits = [Exhibit(letter="A", target=TWO)]
    with pytest.raises(store.CycleError, match="one"):
        store.save_record(root, one)
    assert not store.load_collection(root).inquiries[ONE].exhibits


def test_records_that_could_not_be_reloaded_are_not_written(root):
    lines = [Line(id=f"ln-{n:08x}", question="x" * 20_000) for n in range(60)]
    with pytest.raises(store.StoreError, match="too large"):
        store.save_record(root, Inquiry(id=ONE, title="t", lines=lines))
    assert not list(root.glob("inquiries/*"))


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
    for start in [store.init_collection, store.copy_sample]:
        with pytest.raises(store.StoreError):
            start(tmp_path / "full")


def test_a_field_name_cannot_add_lines_to_a_message(root):
    path = root / "documents" / "doc-0123456789abcdef.toml"
    path.write_text('id = "doc-0123456789abcdef"\ntitle = "t"\n"a\\nfake\\nb" = 1\n')
    [error] = store.load_collection(root).errors
    assert "fake" in error.message and "\n" not in error.message
