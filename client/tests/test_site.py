import io
import os
import posixpath
import zipfile
from html.parser import HTMLParser

import pytest

from corroborate import cli, review, site, store, transfer
from corroborate.model import Comment, Document, Exhibit, Inquiry, Line, When, new_id

HOSTILE = '"><script>alert(1)</script><img src=x onerror=alert(1)>{{ 7*7 }}'
KEY = "ab" * 32
TRUST = 'format = 1\ntitle = "Our site"\nlicence = "CC0-1.0"\n'


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def add_document(root, title, **fields):
    return store.save_record(root, Document(id=new_id("doc"), title=title, **fields))


def add_inquiry(root, title, cites, answer="Yes", **fields):
    exhibits = [Exhibit(letter="ABC"[n], target=t.id, part=HOSTILE) for n, t in enumerate(cites)]
    line = Line(id=new_id("ln"), question=HOSTILE, answer=answer)
    line.exhibits = [e.letter for e in exhibits]
    fields = {"conclusion": "It is.", **fields}
    record = Inquiry(id=new_id("inq"), title=title, exhibits=exhibits, lines=[line], **fields)
    return store.save_record(root, record)


@pytest.fixture
def root(tmp_path):
    store.init_collection(tmp_path / "collection", title="Unreviewed title")
    return tmp_path / "collection"


@pytest.fixture
def out(tmp_path):
    return tmp_path / "site"


@pytest.fixture
def trust(tmp_path):
    path = tmp_path / "trust.toml"
    path.write_text(TRUST)
    return path


def files(folder):
    return {p.relative_to(folder).as_posix(): p for p in folder.rglob("*") if p.is_file()}


def preview(root, out):
    return site.build(root, out, root / "no-trust-list", preview=True)


def publish(monkeypatch, *inquiries, statements=None):
    published = review.Publication({i.id: [KEY] for i in inquiries}, statements or {})
    monkeypatch.setattr(review, "publication", lambda root, collection, trust: published)


def test_preview_is_safe_html_with_working_relative_links(root, out):
    document = add_document(root, HOSTILE, url="https://example.org/a?b=1&c=2", notes=HOSTILE)
    basis = add_inquiry(root, HOSTILE, [document], answer="", when=When(start="2006"), where=HOSTILE)
    top = add_inquiry(
        root,
        "Top",
        [basis],
        note=HOSTILE,
        comments=[Comment(id=new_id("cm"), by=HOSTILE, text=HOSTILE)],
    )
    store.save_record(root, top.model_copy(update={"withdrawn": True}))
    written = preview(root, out)

    assert written == sorted(set(files(out)) - {".corroborate-site"})
    html = [name for name in written if name.endswith(".html")]
    assert len(html) == 5
    for name in html:
        text = files(out)[name].read_text("utf-8")
        assert "PREVIEW. Not reviewed." in text and "noindex" in text
        assert "default-src 'none'; style-src 'self'; base-uri 'none'; form-action 'none'" in text
        for tag, attrs in Page(text).tags:
            assert tag not in ("script", "img", "form", "iframe")
            assert not any(a == "style" or a.startswith("on") for a in attrs)
            link = attrs.get("href")
            if not link:
                continue
            if link.startswith("https://"):
                assert tag == "a" and attrs["rel"] == "noreferrer noopener"
            else:
                assert posixpath.normpath(posixpath.join(posixpath.dirname(name), link)) in written
    page = files(out)[f"inquiries/{top.id}.html"].read_text("utf-8")
    assert "This inquiry is withdrawn." in page and "Rests on a hypothesis" in page
    assert f'<a href="{basis.id}.html">' in page


def test_default_build_shows_nothing_unreviewed(root, out, trust):
    document = add_document(root, "Secret paper", notes="Secret notes")
    inquiry = add_inquiry(root, "Secret question", [document])
    args = ["site", "--collection", str(root), "--out", str(out), "--trust", str(trust)]
    assert cli.main(args) == 0
    text = everything(out)
    for leak in ("Secret", "Unreviewed", inquiry.id, document.id, HOSTILE):
        assert leak not in text
    assert "Nothing is published yet." in text
    if os.name != "nt":  # Windows has no such permissions
        assert (out / "index.html").stat().st_mode & 0o777 == 0o644


def everything(out):
    """All the text in the site, the zip's files included."""
    with zipfile.ZipFile(out / "collection.zip") as zipped:
        inside = [zipped.read(name).decode() for name in zipped.namelist()]
    pages = [p.read_text("utf-8") for name, p in files(out).items() if name != "collection.zip"]
    return "\n".join([*pages, *inside, *files(out)])


def test_only_published_records_reach_the_site(root, out, trust, monkeypatch):
    shown_doc, hidden_doc = add_document(root, "Shown paper"), add_document(root, "Hidden paper")
    shown = add_inquiry(root, "Shown question", [shown_doc])
    hidden = add_inquiry(root, "Hidden question", [hidden_doc, shown_doc])
    (root / "documents" / "secret-name.toml").write_text("broken")
    trust.write_text(f'{TRUST}[[key]]\npublic = "{KEY}"\nlabel = "Private label"\n')
    publish(monkeypatch, shown, statements={f"signatures/{shown.id}/{KEY}.sig": b"signed"})
    site.build(root, out, trust, preview=False)

    text = everything(out)
    for leak in ("Hidden", hidden.id, hidden_doc.id, "Private label", "Unreviewed", "secret-name"):
        assert leak not in text
    assert "PREVIEW" not in text and "noindex" not in text
    assert "Our site" in text and "Shown paper" in text and KEY[:16] in text
    with zipfile.ZipFile(out / "collection.zip") as zipped:
        assert f"signatures/{shown.id}/{KEY}.sig" in zipped.namelist()

    # Unpublishing removes the pages, and a file somebody else put there stays.
    (out / "robots.txt").write_text("mine")
    publish(monkeypatch)
    site.build(root, out, trust, preview=False)
    pages = set(files(out)) - {".corroborate-site"}
    assert pages == {"index.html", "timeline.html", "style.css", "collection.zip", "robots.txt"}
    assert "Nothing is published yet." in (out / "index.html").read_text("utf-8")
    assert "Shown" not in everything(out)


def test_download_is_a_normal_collection_zip(root, out):
    document = add_document(root, "Paper")
    add_inquiry(root, "Question", [document])
    preview(root, out)
    downloaded = transfer.read_zip((out / "collection.zip").read_bytes())
    exported = transfer.read_zip(transfer.export_zip(root))
    assert downloaded == exported == store.load_collection(root)
    with zipfile.ZipFile(io.BytesIO((out / "collection.zip").read_bytes())) as zipped:
        assert zipped.read(f"documents/{document.id}.toml") == store.dump_record(document)


def test_refuses_folders_it_could_damage(root, out, tmp_path):
    out.mkdir()
    (out / "keep.txt").write_text("mine")
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "elsewhere")
    for folder in (out, link, root, root / "site", tmp_path, out / "keep.txt"):
        with pytest.raises(store.StoreError):
            preview(root, folder)
    assert list(files(out)) == ["keep.txt"]
    assert not (root / "site").exists()

    (out / "keep.txt").unlink()
    preview(root, out)
    (out / "documents").symlink_to(tmp_path)
    with pytest.raises(store.StoreError):
        preview(root, out)


def test_a_tampered_file_list_deletes_nothing_of_anyone_else(root, out, tmp_path):
    preview(root, out)
    (tmp_path / "victim").write_text("mine")
    (out / "notes.txt").write_text("mine")
    with (out / ".corroborate-site").open("a") as listed:
        listed.write(f"../victim\n{tmp_path / 'victim'}\nnotes.txt\n")
    preview(root, out)
    assert (tmp_path / "victim").exists() and (out / "notes.txt").exists()


@pytest.mark.parametrize(
    "text",
    [
        "format = 2\ntitle = 'T'\nlicence = 'L'\n",
        "title = 'T'\nlicence = 'L'\n",
        TRUST + "extra = 1\n",
        TRUST + "[[key]]\npublic = 'short'\n",
        "not toml [",
    ],
)
def test_bad_trust_list_builds_nothing(root, out, trust, text):
    trust.write_text(text)
    with pytest.raises(store.StoreError, match="Trust list"):
        site.build(root, out, trust, preview=False)
    assert not out.exists()


def test_trust_list_inside_the_collection_is_refused(root, out):
    (root / "trust.toml").write_text(TRUST)
    with pytest.raises(store.StoreError, match="inside the collection"):
        site.build(root, out, root / "trust.toml", preview=False)
