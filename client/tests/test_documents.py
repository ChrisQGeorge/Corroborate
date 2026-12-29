import hashlib
import io
from datetime import date

import pytest
from fastapi.testclient import TestClient

from corroborate import store
from corroborate.web import documents
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"
BYTES = b"the original file"
HASH = hashlib.sha256(BYTES).hexdigest()
TODAY = date.today().isoformat()


@pytest.fixture
def client(tmp_path):
    store.init_collection(tmp_path)
    app = create_app(tmp_path, PORT)
    return TestClient(app, base_url=OWN, headers={"origin": OWN})


def post(client, path, data=None, content=None):
    data = {"token": client.app.state.token, **(data or {})}
    # The empty part is what a browser sends for a file box left empty.
    name, body = ("scan.pdf", content) if content is not None else ("", b"")
    return client.post(path, data=data, files={"file": (name, body)})


def saved(client):
    return list(store.load_collection(client.app.state.root).documents.values())


def snapshot(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_add_and_change_a_document(client):
    fields = {"title": "Flight log", "url": "https://example.org/a", "source_id": "X-1"}
    page = post(client, "/documents", fields)
    assert page.status_code == 200 and 'href="https://example.org/a" rel="noreferrer' in page.text
    [document] = saved(client)
    assert (document.title, document.source_id, document.sha256) == ("Flight log", "X-1", "")
    assert "Flight log" in client.get("/documents").text

    change = {"title": "Log", "revision": "1"}
    assert post(client, f"/documents/{document.id}", change).status_code == 200
    assert saved(client)[0].title == "Log"
    assert post(client, f"/documents/{document.id}", change).status_code == 409  # stale page
    assert client.get("/documents/doc-0000000000000000").status_code == 404


@pytest.mark.parametrize("fields", [
    {"title": ""},
    {"title": "a", "url": "javascript:alert(1)"},
    {"title": "a", "date": "2020-13"},
    {"title": "a", "sha256": "abc"},
    {"title": "a", "sha256": "g" * 64},
])
def test_bad_values_are_refused(client, fields):
    assert post(client, "/documents", fields).status_code == 400
    assert saved(client) == []


def test_typed_text_is_escaped(client):
    page = post(client, "/documents", {"title": "<b>x</b>", "notes": '"><script>'})
    assert "<b>x" not in page.text and "<script>" not in page.text


def test_chosen_file_is_hashed_and_wins_over_a_typed_hash(client):
    post(client, "/documents", {"title": "a", "sha256": "0" * 64}, BYTES)
    [document] = saved(client)
    assert (document.sha256, document.sha256_date) == (HASH, TODAY)
    # Only the collection's own files exist: the upload was not kept.
    assert all(p.suffix == ".toml" for p in client.app.state.root.rglob("*") if p.is_file())


def test_typed_hash_and_its_date(client):
    post(client, "/documents", {"title": "a", "sha256": HASH.upper(), "sha256_date": "2020-01-02"})
    [document] = saved(client)
    path = f"/documents/{document.id}"
    assert (document.sha256, document.sha256_date) == (HASH, "2020-01-02")

    def change(revision, sha256, day):
        fields = {"title": "a", "revision": revision, "sha256": sha256, "sha256_date": day}
        post(client, path, fields)
        return saved(client)[0].sha256_date

    assert change("1", HASH, "") == ""  # same hash, date removed on purpose
    assert change("2", "1" * 64, "") == TODAY
    assert change("3", "", TODAY) == ""  # no hash, no date
    post(client, path, {"title": "a", "revision": "4", "sha256": HASH, "sha256_date": "2020-01-02"})
    assert change("5", "2" * 64, "2020-01-02") == TODAY  # the old date was left in the box


def test_check_a_file(client):
    post(client, "/documents", {"title": "a"}, BYTES)
    [document] = saved(client)
    before = snapshot(client.app.state.root)
    path = f"/documents/{document.id}/check"
    assert "This file matches the one that was cited." in post(client, path, content=BYTES).text
    other = post(client, path, content=BYTES + b"!")
    assert "This file differs from the one that was cited." in other.text
    assert post(client, path).status_code == 400  # nothing chosen
    assert snapshot(client.app.state.root) == before


def test_no_check_form_without_a_hash(client):
    page = post(client, "/documents", {"title": "a"})
    assert "Check a file" not in page.text


def test_hash_limit(client):
    assert documents.hash_file(io.BytesIO(BYTES), limit=len(BYTES)) == HASH
    with pytest.raises(ValueError):
        documents.hash_file(io.BytesIO(BYTES), limit=len(BYTES) - 1)
    too_big = bytes(documents.MAX_HASH_BYTES + 1)
    response = post(client, "/documents", {"title": "a"}, too_big)
    assert response.status_code == 400 and "another tool" in response.text
    assert saved(client) == []
