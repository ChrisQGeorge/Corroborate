import io
import re
import zipfile

import pytest
from fastapi.testclient import TestClient

from corroborate import store, transfer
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
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return set(archive.namelist())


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
    assert markdown.headers["content-disposition"] == f'attachment; filename="{top.id}.md"'
    single = client.get(f"/inquiries/{top.id}/export.zip")
    assert single.headers["content-disposition"] == f'attachment; filename="{top.id}.zip"'
    assert zip_names(single) == one
    whole = client.get("/export.zip")
    assert whole.headers["content-disposition"] == 'attachment; filename="collection.zip"'
    assert zip_names(whole) == one | {f"documents/{other.id}.toml"}


@pytest.mark.parametrize("name", ["export.md", "export.zip"])
def test_download_of_an_unknown_inquiry_is_404(client, name):
    assert client.get(f"/inquiries/inq-0000000000000000/{name}").status_code == 404


def upload(client, data):
    token = {"token": client.app.state.token}
    return client.post("/import", data=token, files={"file": ("in.zip", data)})


def confirm(client, page, replace=(), import_id=None):
    shown = re.search(r'name="import_id" value="([0-9a-f]+)"', page.text)
    data = {"token": client.app.state.token, "import_id": import_id or shown[1]}
    data["replace"] = list(replace)
    return client.post("/import/apply", data=data, follow_redirects=False)


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*.toml")}


def test_import_into_an_empty_collection_gives_identical_records(client, root, tmp_path):
    base = add_inquiry(root, "Base", cites=[add_document(root)])
    add_inquiry(root, "Top", cites=[base])
    other = make_client(tmp_path / "other")

    page = upload(other, client.get("/export.zip").content)
    assert "New (3)" in page.text
    done = confirm(other, page)

    assert done.status_code == 303
    assert "Records written: 3." in other.get(done.headers["location"]).text
    records = {name: data for name, data in files(root).items() if "/" in name}
    assert {n: d for n, d in files(tmp_path / "other").items() if "/" in n} == records


@pytest.fixture
def incoming(root, tmp_path):
    """A zip with one new, one unchanged and one changed record compared with root."""
    same = add_document(root, "Same")
    mine = add_inquiry(root, "Mine", answer="Old answer")
    theirs = tmp_path / "theirs"
    make_client(theirs)
    store.write_record(theirs, same)
    store.write_record(theirs, mine)
    changed = mine.model_copy(deep=True)
    changed.lines[0].answer = "New <script>alert(1)</script> answer"
    store.save_record(theirs, changed)
    added = add_document(theirs, "Brand new")
    return transfer.export_zip(theirs), mine.id, added.id


def test_preview_shows_changes_and_writes_nothing(client, root, incoming):
    data, _, _ = incoming
    before = files(root)

    page = upload(client, data).text

    assert "New (1)" in page
    assert "Brand new" in page
    assert "Changed (1)" in page
    assert "newer" in page
    assert "Already the same: 1." in page
    assert "Old answer" in page
    assert "New &lt;script&gt;" in page
    assert "<script>" not in page
    assert files(root) == before


@pytest.mark.parametrize("ticked", [False, True])
def test_changed_records_are_replaced_only_when_ticked(client, root, incoming, ticked):
    data, mine, added = incoming
    page = upload(client, data)

    assert confirm(client, page, replace=[mine] if ticked else []).status_code == 303

    collection = store.load_collection(root)
    assert added in collection.documents
    assert collection.inquiries[mine].lines[0].answer.startswith("New" if ticked else "Old")


def test_a_change_after_the_preview_gives_a_fresh_preview(client, root, incoming):
    data, mine, _ = incoming
    page = upload(client, data)
    record = store.load_collection(root).inquiries[mine]
    record.lines[0].answer = "Edited meanwhile"
    store.save_record(root, record)
    before = files(root)

    fresh = confirm(client, page, replace=[mine])

    assert fresh.status_code == 409
    assert "Edited meanwhile" in fresh.text
    assert files(root) == before
    assert confirm(client, fresh, replace=[mine]).status_code == 303


def test_only_the_latest_preview_can_be_confirmed_and_only_once(client, root, incoming):
    data, mine, _ = incoming
    first = upload(client, data)
    second = upload(client, data)
    before = files(root)

    stale = confirm(client, first, replace=[mine])
    assert stale.status_code == 409
    assert files(root) == before
    latest = confirm(client, second)  # the refusal above replaced this preview too
    assert latest.status_code == 409
    assert confirm(client, latest).status_code == 303
    assert confirm(client, latest).status_code == 409


def test_bad_or_missing_uploads_are_refused(client, root):
    assert upload(client, b"not a zip").status_code == 400
    token = {"token": client.app.state.token}
    assert client.post("/import", data=token).status_code == 400
    assert client.app.state.pending_import is None
