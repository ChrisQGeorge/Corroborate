
import pytest
from fastapi.testclient import TestClient

from corroborate import store
from corroborate.model import Document, Inquiry, Line
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"
DOC = "doc-" + "1" * 16
FIRST = "inq-" + "1" * 16
SECOND = "inq-" + "2" * 16
@pytest.fixture
def client(tmp_path):
    store.init_collection(tmp_path)
    store.save_record(tmp_path, Document(id=DOC, title="Flight log", url="https://example.org/a"))
    store.save_record(tmp_path, Inquiry(id=FIRST, title="First question"))
    store.save_record(tmp_path, Inquiry(id=SECOND, title="Second question"))
    app = create_app(tmp_path, PORT)
    return TestClient(app, base_url=OWN, headers={"origin": OWN})


def get(client, inquiry_id):
    return store.load_collection(client.app.state.root).inquiries[inquiry_id]


def read(client, inquiry_id):
    return client.get(f"/inquiries/{inquiry_id}").text


def test_list_and_create(client):
    home = client.get("/").text
    assert "First question" in home and "badge-unfinished" in home
    data = {"token": client.app.state.token, "title": "Third question"}
    page = client.post("/inquiries", data=data)
    assert page.status_code == 200 and "Third question" in page.text
    assert client.get("/inquiries/inq-0000000000000000").status_code == 404


def test_broken_file_is_listed(client):
    (client.app.state.root / "inquiries" / f"inq-{'9' * 16}.toml").write_text("not = = toml", encoding="utf-8")
    assert "could not be loaded" in client.get("/").text


def test_read_view_marks_a_gap(client):
    inquiry = get(client, FIRST)
    inquiry.lines.append(Line(id="ln-00000000", question="Which layer?"))
    store.save_record(client.app.state.root, inquiry)
    assert "Open gap." in read(client, FIRST) and "badge-hypothesis" in read(client, FIRST)
