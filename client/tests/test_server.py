import re
from pathlib import Path

import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient

from corroborate import store
from corroborate.model import Document
from corroborate.web import security
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"
WEB = Path(__file__).parent.parent / "corroborate" / "web"


@pytest.fixture
def app(tmp_path):
    store.init_collection(tmp_path / "collection")
    app = create_app(tmp_path / "collection", PORT)
    changes = []
    app.state.changes = changes
    app.add_api_route("/probe", lambda: changes.append(1), methods=["POST"])
    return app


@pytest.fixture
def client(app):
    return TestClient(app, base_url=OWN, headers={"origin": OWN})


def post(client, **kwargs):
    kwargs.setdefault("data", {"token": client.app.state.token})
    return client.post("/probe", **kwargs)


def assert_protected(response):
    for name, value in security.HEADERS.items():
        assert response.headers[name] == value


def test_own_requests_work(client):
    page = client.get("/")
    assert page.status_code == 200
    assert_protected(page)
    assert_protected(client.get("/static/style.css"))
    assert post(client).status_code == 200
    assert client.app.state.changes == [1]


@pytest.mark.parametrize(
    "host", ["localhost:8765", "127.0.0.1", "127.0.0.1:8766", "evil.example:8765", "[::1]:8765"]
)
def test_wrong_host_is_refused(client, host):
    for path in ("/", "/static/style.css"):
        response = client.get(path, headers={"host": host})
        assert response.status_code == 400
        assert_protected(response)


@pytest.mark.parametrize(
    "origin", ["", "null", "http://evil.example", "http://localhost:8765", "https://127.0.0.1:8765"]
)
def test_wrong_origin_changes_nothing(client, origin):
    assert post(client, headers={"origin": origin}).status_code == 403
    assert client.app.state.changes == []


def test_missing_origin_changes_nothing(app):
    client = TestClient(app, base_url=OWN)
    assert post(client).status_code == 403
    assert app.state.changes == []


@pytest.mark.parametrize("data", [{}, {"token": ""}, {"token": "wrong"}, {"token": "é"}])
def test_wrong_token_changes_nothing(client, data):
    response = post(client, data=data)
    assert response.status_code == 403
    assert "out of date" in response.text
    assert_protected(response)
    assert client.app.state.changes == []


def test_token_in_the_address_does_not_count(client):
    token = client.app.state.token
    assert client.post("/probe", params={"token": token}).status_code == 403


def test_each_launch_has_its_own_token(tmp_path):
    assert create_app(tmp_path, PORT).state.token != create_app(tmp_path, PORT).state.token


def test_body_size_must_be_declared_and_small(client):
    too_big = str(security.MAX_BODY_BYTES + 1)
    assert post(client, headers={"content-length": too_big}).status_code == 413
    assert post(client, headers={"content-length": "-1"}).status_code == 411
    assert post(client, headers={"transfer-encoding": "chunked"}).status_code == 411
    assert client.post("/probe", content=iter([b"token=x"])).status_code == 411
    assert client.app.state.changes == []


def test_other_methods_are_refused(client):
    for method in ("PUT", "PATCH", "DELETE", "OPTIONS"):
        assert client.request(method, "/").status_code == 405


def test_no_api_pages(client):
    for path in ("/docs", "/redoc", "/openapi.json", "/nowhere"):
        response = client.get(path)
        assert response.status_code == 404
        assert_protected(response)


@pytest.mark.parametrize(
    "error, status",
    [(store.StoreError, 400), (store.StaleError, 409), (RuntimeError, 500), (None, 400)],
)
def test_error_pages_are_escaped_and_protected(app, client, error, status):
    def fail():
        if error:
            raise error("<script>alert(1)</script>")
        Document(id="doc-0000000000000000", title="")  # a pydantic ValidationError

    app.add_api_route("/fail", fail)
    response = client.get("/fail")
    assert response.status_code == status
    assert "<script>" not in response.text
    assert_protected(response)


def test_large_uploads_stay_in_memory(app, client):
    async def probe(file: UploadFile):
        return {"on_disk": file.file._rolled}

    app.add_api_route("/upload", probe, methods=["POST"])
    files = {"file": ("big.bin", bytes(5 * 1024 * 1024))}
    response = client.post("/upload", data={"token": app.state.token}, files=files)
    assert response.json() == {"on_disk": False}


def test_templates_and_css_load_nothing_from_elsewhere():
    for path in [*WEB.glob("templates/*.html"), *WEB.glob("static/*")]:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"<script|\sstyle=|\son[a-z]+=|\ssrc=[\"']?(https?:|//)", text), path
        assert not re.search(r"@import|url\(", text), path
