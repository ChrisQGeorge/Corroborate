"""Getting a hash from DOJ. Nothing here contacts DOJ: the name is pointed at a local server."""

import hashlib
import http.client
import http.server
import socket
import ssl
import threading
import time

import pytest
from fastapi.testclient import TestClient

from corroborate import doj, fetch, store, transfer
from corroborate.model import Document, Exhibit, Inquiry, new_id
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"
PDF = b"%PDF-1.4 not really"
HASH = hashlib.sha256(PDF).hexdigest()
NUMBER = "EFTA00000333"
PATH = "/epstein/files/DataSet%201/EFTA00000333.pdf"


class Doj(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, dict(self.headers), time.monotonic()))
        self.server.before()
        status, headers, body = self.server.answer
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


def pdf(body=PDF, length=None, kind="application/pdf", status=200):
    return status, {"Content-Type": kind, "Content-Length": str(length or len(body))}, body


@pytest.fixture
def server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Doj)
    server.requests, server.answer, server.before = [], pdf(), lambda: None
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def lookups(server):
    """Every name the process looks up. DOJ's leads to the local server, others nowhere."""
    names, real = [], socket.getaddrinfo

    def lookup(host, port, *args, **kwargs):
        names.append((host, port))
        if host != "www.justice.gov":
            raise OSError("no such host in this test")
        return real("127.0.0.1", server.server_port, *args, **kwargs)

    # A patch of its own: a test that undoes its patches must never open the way to DOJ.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(socket, "getaddrinfo", lookup)
        yield names


def plain():
    """The real connection without TLS, which the local server does not speak."""
    return http.client.HTTPConnection(doj.HOST, timeout=10)


@pytest.fixture
def app(tmp_path, lookups):
    store.init_collection(tmp_path / "collection")
    app = create_app(tmp_path / "collection", PORT, tmp_path / "settings.toml")
    app.state.fetcher.connect, app.state.fetcher.gap = plain, 0
    return app


@pytest.fixture
def client(app):
    return TestClient(app, base_url=OWN, headers={"origin": OWN})


def post(client, path, **data):
    response = client.post(path, data={"token": client.app.state.token, **data})
    client.app.state.fetcher.wait()
    return response


def add(root, cited=True, **fields):
    document = Document(id=new_id("doc"), title="d", **{"source_id": NUMBER, **fields})
    store.save_record(root, document)
    if cited:
        exhibit = Exhibit(letter="A", target=document.id)
        store.save_record(root, Inquiry(id=new_id("inq"), title="q", exhibits=[exhibit]))
    return document.id


def read(root, document_id):
    return store.load_collection(root).documents[document_id]


def fetched(client, document_id):
    """Say yes, press the button, and return the status shown."""
    client.app.state.fetcher.set_consent(True)
    post(client, f"/documents/{document_id}/fetch")
    return client.app.state.fetcher.status.get(document_id, "")


def test_nothing_is_contacted_before_a_yes(client, app, lookups, server, tmp_path):
    root = app.state.root
    document_id = add(root)
    for path in ("/", "/documents", f"/documents/{document_id}", "/export.zip", "/doj"):
        assert client.get(path).status_code == 200
    page = post(client, f"/documents/{document_id}/fetch")
    assert "yes, 18 or over" in page.text and "your IP address" in page.text
    assert lookups == [] and server.requests == []

    post(client, "/doj", answer="no")
    page = post(client, f"/documents/{document_id}/fetch")
    assert "is off" in page.text and "yes, 18 or over" not in page.text
    assert lookups == [] and app.state.fetcher.consent() is False
    post(client, "/doj", answer="yes")  # what was asked for while it was off stays dropped
    assert lookups == []


def test_start_load_and_import_never_fetch_even_after_a_yes(client, app, lookups, tmp_path):
    other = tmp_path / "other"
    store.init_collection(other)
    add(other)
    app.state.fetcher.set_consent(True)
    client.post("/import", data={"token": app.state.token},
                files={"file": ("a.zip", transfer.export_zip(other))})
    post(client, "/import/apply", import_id=app.state.pending_import[0])
    [document_id] = store.load_collection(app.state.root).documents
    for path in ("/", f"/documents/{document_id}", "/export.zip"):
        client.get(path)
    app.state.fetcher.wait()
    assert lookups == []


def test_yes_to_the_question_gets_what_was_waiting(client, app, lookups, server):
    root = app.state.root
    post(client, "/documents", title="t", source_id=NUMBER, url="https://evil.example/x.pdf")
    [document_id] = store.load_collection(root).documents
    assert lookups == []  # not cited yet
    post(client, "/inquiries", title="q")
    [inquiry] = store.load_collection(root).inquiries.values()
    page = post(client, f"/inquiries/{inquiry.id}", new_target=document_id,
                version=store.version_of(inquiry))
    assert "answer the question on the" in page.text
    assert "yes, 18 or over" in client.get(f"/inquiries/{inquiry.id}").text and lookups == []

    post(client, "/doj", answer="yes")
    assert read(root, document_id).sha256 == HASH
    assert read(root, document_id).sha256_date and read(root, document_id).url.startswith("https://evil")
    assert lookups == [("www.justice.gov", 80)]
    [(path, headers, _)] = server.requests
    assert path == PATH and headers["Cookie"] == "justiceGovAgeVerified=true"
    assert headers["User-Agent"] == "corroborate/0.1"
    assert not list(root.rglob("*.pdf"))


def test_saving_again_does_not_ask_doj_again(client, app, server):
    server.answer = pdf(status=404)
    app.state.fetcher.set_consent(True)
    document_id = add(app.state.root, cited=False)
    post(client, "/inquiries", title="q")
    [inquiry] = store.load_collection(app.state.root).inquiries.values()
    path = f"/inquiries/{inquiry.id}"
    post(client, path, new_target=document_id, version=store.version_of(inquiry))
    [inquiry] = store.load_collection(app.state.root).inquiries.values()
    post(client, path, note="more", version=store.version_of(inquiry))
    assert len(server.requests) == 1


@pytest.mark.parametrize(
    "answer, message",
    [
        (pdf(status=404), "no file at this address"),
        (pdf(status=403), "status 403"),
        (pdf(status=429), "status 429"),
        (pdf(status=500), "status 500"),
        ((302, {"Location": "https://evil.example/x.pdf", "Content-Length": "0"}, b""), "302"),
        (pdf(b"<html>Are you 18?</html>", kind="text/html"), "a web page"),
        (pdf(b"<html>Are you 18?</html>"), "not a PDF"),
        (pdf(length=len(PDF) + 10), "cut off"),
        ((200, {"Content-Type": "application/pdf"}, PDF), "how long"),
        ((200, {"Content-Type": "application/pdf", "Transfer-Encoding": "chunked"},
          b"5\r\n%PDF-\r\n"), "whole file"),
    ],
)
def test_no_hash_from_a_bad_answer(client, app, server, lookups, answer, message):
    server.answer = answer
    document_id = add(app.state.root)
    assert message in fetched(client, document_id)
    assert read(app.state.root, document_id).sha256 == ""
    # One try, to DOJ only: no retry, and a redirect is not followed.
    assert lookups == [("www.justice.gov", 80)] and len(server.requests) == 1


def test_limits_on_size_and_time(client, app, monkeypatch):
    document_id = add(app.state.root)
    monkeypatch.setattr(fetch, "SIZE_LIMIT", 4)
    assert "larger" in fetched(client, document_id)
    monkeypatch.setattr(fetch, "SIZE_LIMIT", 1_000)
    monkeypatch.setattr(fetch, "TIME_LIMIT", -1)
    assert "too long" in fetched(client, document_id)


def test_a_proxy_is_ignored_and_tls_is_verified(lookups, monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://proxy.example:3128")
    # The real connection: the local server cannot do TLS, so there is no hash.
    with pytest.raises(fetch.Failed):
        fetch.download_hash(333)
    assert lookups == [("www.justice.gov", 443)]
    context = fetch.connect()._context
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


@pytest.mark.parametrize(
    "source_id",
    ["EFTA00000333@evil.example", "//evil.example/EFTA00000333", "EFTA00000333\\..\\x",
     "https://evil.example/", "EFTA00005600"],
)
def test_a_source_id_cannot_choose_the_address(client, app, lookups, source_id):
    document_id = add(app.state.root, source_id=source_id, url="https://evil.example/a.pdf")
    assert fetched(client, document_id) == "" and lookups == []


def test_a_recorded_hash_is_never_replaced(client, app, server):
    root = app.state.root
    document_id = add(root)
    typed = "ab" * 32

    def type_a_hash():
        store.save_record(root, read(root, document_id).model_copy(update={"sha256": typed}))

    server.before = type_a_hash
    assert "changed in the meantime" in fetched(client, document_id)
    assert read(root, document_id).sha256 == typed
    server.before = lambda: None
    post(client, f"/documents/{document_id}/fetch")
    assert len(server.requests) == 1  # a document with a hash is not asked about


def test_requests_are_spaced(client, app, server):
    assert fetch.GAP == 10 and fetch.Fetcher(app.state.root, None).gap == 10
    app.state.fetcher.gap = 0.3
    for document_id in (add(app.state.root), add(app.state.root)):
        fetched(client, document_id)
    first, second = (when for _, _, when in server.requests)
    assert second - first >= 0.3


def test_the_answer_stays_out_of_the_collection(client, app, tmp_path):
    settings = tmp_path / "settings.toml"
    for text in ("", "doj_fetch = \"yes\"\n", "doj_fetch = 1\n", "not toml ["):
        settings.write_text(text)
        assert app.state.fetcher.consent() is None
    post(client, "/doj", answer="yes")
    assert app.state.fetcher.consent() is True
    assert b"doj_fetch" not in transfer.export_zip(app.state.root)
    assert not (app.state.root / "settings.toml").exists()
    assert fetch.Fetcher(app.state.root, None).consent() is None


def test_another_page_cannot_give_the_answer(client, app):
    token = app.state.token
    assert client.post("/doj", data={"answer": "yes"}).status_code == 403
    other = {"origin": "http://evil.example"}
    data = {"answer": "yes", "token": token}
    assert client.post("/doj", data=data, headers=other).status_code == 403
    assert app.state.fetcher.consent() is None


def test_spacing_holds_across_running_copies_and_restarts(app, tmp_path, server):
    """Two apps, or one started again, share the settings file and so the clock."""
    settings = tmp_path / "settings.toml"
    client = TestClient(app, base_url=OWN, headers={"origin": OWN})
    other = create_app(app.state.root, PORT, settings)
    other.state.fetcher.connect = plain
    app.state.fetcher.gap = other.state.fetcher.gap = 0.5
    post(client, "/doj", answer="yes")
    first, second = add(app.state.root), add(app.state.root)
    app.state.fetcher.request(first)
    other.state.fetcher.request(second)
    app.state.fetcher.wait()
    other.state.fetcher.wait()
    restarted = fetch.Fetcher(app.state.root, settings, plain, gap=0.5)
    restarted.request(add(app.state.root))
    restarted.wait()
    times = [when for _, _, when in server.requests]
    assert len(times) == 3
    assert all(later - sooner >= 0.5 for sooner, later in zip(times, times[1:]))


def test_no_request_if_the_clock_file_cannot_be_kept(client, app, tmp_path, lookups):
    (tmp_path / "settings.toml.last-request").mkdir()
    document_id = add(app.state.root)
    assert "Nothing was requested" in fetched(client, document_id)
    assert lookups == []


CHUNKED = (
    b"HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\nTransfer-Encoding: chunked\r\n"
)


@pytest.mark.parametrize(
    ("start", "drip", "every"),
    [
        (b"HTTP/1.1 200 ", b"O", 0.1),  # the status line
        (b"HTTP/1.1 200 OK\r\n", b"X-h: 1\r\n", 0.1),  # headers
        (CHUNKED + b"\r\n5", b";", 0.1),  # a chunk-size line
        (CHUNKED + b"\r\n5\r\n%PDF-\r\n0\r\n", b"X-t: 1\r\n", 0.1),  # trailers
        (CHUNKED + b"\r\n5\r\n%PDF-\r\n0\r\n", b"X-t: 1\r\n" * 1000, 0),  # a flood
    ],
)
def test_the_time_limit_covers_the_whole_answer(monkeypatch, lookups, server, start, drip, every):
    stop = time.monotonic() + 8

    def handle(handler):
        handler.wfile.write(start)
        try:
            while time.monotonic() < stop:
                handler.wfile.write(drip)
                time.sleep(every)
        except OSError:
            pass  # the app hung up
        handler.close_connection = True

    monkeypatch.setattr(Doj, "do_GET", handle)
    monkeypatch.setattr(fetch, "TIME_LIMIT", 0.5)
    began = time.monotonic()
    with pytest.raises(fetch.Failed, match="too long"):
        fetch.download_hash(333, plain)
    assert time.monotonic() - began < 3
