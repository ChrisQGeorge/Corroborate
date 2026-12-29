import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from corroborate import store
from corroborate.model import Document, Exhibit, Inquiry, Line, When, new_id
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"


def make_client(root):
    store.init_collection(root)
    return TestClient(create_app(root, PORT), base_url=OWN, headers={"origin": OWN})


@pytest.fixture
def root(tmp_path):
    return tmp_path / "collection"


@pytest.fixture
def client(root):
    return make_client(root)


def add_document(root, title="Flight log"):
    return store.save_record(root, Document(id=new_id("doc"), title=title))


def add_inquiry(root, title, cites=(), answer="Yes", start="", **fields):
    exhibits = [Exhibit(letter="ABC"[n], target=target.id) for n, target in enumerate(cites)]
    line = Line(id=new_id("ln"), question="Is it so?", answer=answer)
    line.exhibits = [e.letter for e in exhibits]
    inquiry = Inquiry(
        id=new_id("inq"),
        title=title,
        conclusion="It is.",
        when=When(start=start) if start else None,
        exhibits=exhibits,
        lines=[line],
        **fields,
    )
    return store.save_record(root, inquiry)


def zip_names(response):
    with zipfile.ZipFile(io.BytesIO(response.content)) as zipped:
        return set(zipped.namelist())


def test_timeline_lists_dated_inquiries_in_order_with_state(client, root):
    gap = add_inquiry(root, "Later event", answer="", start="2007")
    first = add_inquiry(root, "Earlier <event>", start="2006-12", where="A house")
    add_inquiry(root, "Not dated")

    page = client.get("/timeline").text

    assert page.index("Earlier &lt;event&gt;") < page.index("Later event")
    assert f'href="/inquiries/{first.id}"' in page
    assert f'href="/inquiries/{gap.id}"' in page
    assert "badge-hypothesis" in page
    assert "badge-complete" in page
    assert "A house" in page
    assert "Not dated" not in page


def test_empty_timeline_says_so(client):
    assert "No inquiry has a date yet." in client.get("/timeline").text


def test_downloads_hold_the_inquiry_and_what_it_cites(client, root):
    document = add_document(root)
    other = add_document(root, "Unrelated")
    base = add_inquiry(root, "Base", cites=[document])
    top = add_inquiry(root, "Top", cites=[base])
    one = {
        "collection.toml",
        f"documents/{document.id}.toml",
        f"inquiries/{base.id}.toml",
        f"inquiries/{top.id}.toml",
    }

    markdown = client.get(f"/inquiries/{top.id}/export.md")
    assert markdown.text.startswith("# Top")
    assert markdown.headers["content-disposition"] == f'attachment; filename="top-{top.id}.md"'
    single = client.get(f"/inquiries/{top.id}/export.zip")
    assert single.headers["content-disposition"] == f'attachment; filename="top-{top.id}.zip"'
    assert zip_names(single) == one
    whole = client.get("/export.zip")
    assert whole.headers["content-disposition"] == 'attachment; filename="collection.zip"'
    assert zip_names(whole) == one | {f"documents/{other.id}.toml"}


@pytest.mark.parametrize("name", ["export.md", "export.zip"])
def test_download_of_an_unknown_inquiry_is_404(client, name):
    assert client.get(f"/inquiries/inq-0000000000000000/{name}").status_code == 404
