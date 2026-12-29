import pytest

from corroborate import site, store

PAGES = {"index.html": b"new", "style.css": b"body {}"}


@pytest.fixture
def root(tmp_path):
    store.init_collection(tmp_path / "collection")
    return tmp_path / "collection"


def test_refuses_folders_it_could_damage(root, tmp_path):
    out = tmp_path / "site"
    out.mkdir()
    (out / "keep.txt").write_text("mine")
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "elsewhere")
    for folder in (out, link, root, root / "site", tmp_path, out / "keep.txt"):
        with pytest.raises(store.StoreError):
            site._old_files(root, folder)


def test_replaces_only_its_own_files(root, tmp_path):
    out = tmp_path / "site"
    site._replace(out, site._old_files(root, out), PAGES)
    (tmp_path / "victim").write_text("mine")
    (out / "notes.txt").write_text("mine")
    with (out / site.LIST).open("a") as listed:
        listed.write("../victim\nnotes.txt\n")
    site._replace(out, site._old_files(root, out), {"index.html": b"newer"})
    assert (out / "index.html").read_bytes() == b"newer"
    assert not (out / "style.css").exists()
    assert (tmp_path / "victim").exists() and (out / "notes.txt").exists()
