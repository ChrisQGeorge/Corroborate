"""Attempts to break each security rule."""

import contextlib
import io
import re
import tempfile
import warnings
import zipfile
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from corroborate import export, store, transfer
from corroborate.model import (
    Comment,
    Document,
    Exhibit,
    Inquiry,
    Line,
    When,
)
from corroborate.web import security
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"
DOC = "doc-" + "a" * 16
OTHER_DOC = "doc-" + "c" * 16
INQ = "inq-" + "b" * 16
INFO = b"format = 1\n"
XSS = "\"'><script>alert(1)</script><img src=x onerror=alert(1)>{{7*7}}"


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "collection"
    store.init_collection(root)
    store.save_record(root, Document(id=DOC, title="d", sha256="0" * 64))
    inquiry = Inquiry(
        id=INQ,
        title="q",
        exhibits=[Exhibit(letter="A", target=DOC)],
        lines=[Line(id="ln-00000000", question="q", exhibits=["A"])],
        comments=[Comment(id="cm-00000000", text="c")],
    )
    store.save_record(root, inquiry)
    return root


@pytest.fixture
def client(root):
    return TestClient(create_app(root, PORT), base_url=OWN, headers={"origin": OWN})


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def make_zip(*entries, compression=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as zipped, warnings.catch_warnings():
        warnings.simplefilter("ignore")  # duplicate names are one of the attempts
        for name, content in entries:
            zipped.writestr(name, content)
    return buffer.getvalue()


def post_routes(app):
    """Every POST route with real ids filled in."""
    values = {
        "document_id": DOC,
        "inquiry_id": INQ,
        "letter": "A",
        "line_id": "ln-00000000",
        "comment_id": "cm-00000000",
    }
    paths = []

    def walk(routes):
        for route in routes:
            if inner := getattr(route, "original_router", None):
                walk(inner.routes)
            elif "POST" in (getattr(route, "methods", None) or ()):
                paths.append(route.path.format(**values))

    walk(app.routes)
    return paths


# Host, Origin, token


@pytest.mark.parametrize(
    "host",
    [
        "localhost:8765", "LOCALHOST:8765", "127.0.0.1.:8765", "127.0.0.1:8765.", "127.1:8765",
        "2130706433:8765", "0.0.0.0:8765", "[::1]:8765", "[::ffff:127.0.0.1]:8765",
        "127.0.0.1:08765", "127.0.0.1:80", "127.0.0.1", "127.0.0.1:8765@evil.example",
        "evil.example", "127.0.0.1:8765, evil.example", "",
    ],
)
def test_host_variants_are_refused(client, host):
    for path in ("/", "/static/style.css", "/export.zip", "/nothing", "/documents/"):
        response = client.get(path, headers={"host": host}, follow_redirects=False)
        assert response.status_code == 400, (host, path)


@pytest.mark.parametrize("hosts", [[], [b"127.0.0.1:8765"] * 2, [b"127.0.0.1:8765", b"evil"]])
def test_missing_or_repeated_host_is_refused(root, hosts):
    """httpx always sends one Host, so the headers are built by hand."""
    app = create_app(root, PORT)
    scope = {"type": "http", "app": app, "method": "GET", "headers": [(b"host", h) for h in hosts]}
    assert security._refusal(security.Request(scope))[0] == 400


def test_there_are_post_routes_to_try(client):
    paths = post_routes(client.app)
    assert len(paths) >= 8
    assert {"/import", "/import/apply"} <= set(paths)


@pytest.mark.parametrize(
    "headers, token",
    [
        ({}, None),
        ({}, "wrong"),
        ({"origin": "http://evil.example"}, "right"),
        ({"origin": "null"}, "right"),
        ({"origin": OWN + "/"}, "right"),
        ({"origin": OWN.upper()}, "right"),
    ],
)
def test_every_post_route_refuses_forgery(client, root, headers, token):
    client.post("/import", files={"file": ("a.zip", make_zip(("collection.toml", INFO)))},
                data={"token": client.app.state.token})
    before, pending = snapshot(root), client.app.state.pending_import
    data = {"revision": "1", "title": "forged", "withdrawn": "yes", "direction": "up"}
    if token:
        data["token"] = client.app.state.token if token == "right" else token
    for path in post_routes(client.app):
        assert client.post(path, data=data, headers=headers).status_code == 403, path
    assert snapshot(root) == before
    assert client.app.state.pending_import is pending


def test_token_elsewhere_than_the_form_is_ignored(client, root):
    token = client.app.state.token
    before = snapshot(root)
    for kwargs in (
        {"params": {"token": token}},
        {"headers": {"x-token": token}, "cookies": {"token": token}},
        {"json": {"token": token}},
        {"files": {"token": ("token", token)}},
    ):
        assert client.post(f"/inquiries/{INQ}", **kwargs).status_code == 403
    assert snapshot(root) == before


def test_token_is_new_at_every_launch_and_not_readable_cross_origin(root, client):
    assert create_app(root, PORT).state.token != client.app.state.token
    response = client.get("/", headers={"origin": "http://evil.example"})
    assert not any(name.startswith("access-control") for name in response.headers)
    preflight = client.options("/inquiries", headers={"origin": "http://evil.example"})
    assert preflight.status_code == 405


def test_get_changes_nothing(client, root):
    before = snapshot(root)
    for path in post_routes(client.app):
        client.get(path, params={"withdrawn": "yes", "title": "x", "written": "1"})
    assert snapshot(root) == before


# CSP and headers


def test_headers_on_errors_downloads_redirects_and_crashes(client, monkeypatch):
    token = client.app.state.token
    responses = [
        client.get(path, follow_redirects=False)
        for path in (
            "/nothing", "/documents/", "/static/nothing", "/import?written=x", "/export.zip",
            f"/inquiries/{INQ}/export.md", f"/inquiries/{INQ}/export.zip", "/inquiries/nothing",
        )
    ]
    responses += [
        client.request("PUT", "/"),
        client.head("/"),
        client.post("/", data={"token": token}),
        client.post("/inquiries", data={"token": token, "title": ""}),
        client.post("/import", data={"token": token}, files={"file": ("a.zip", b"junk")}),
        client.post(
            "/inquiries",
            content=b"--x\r\nbroken",
            headers={"content-type": "multipart/form-data; boundary=x"},
        ),
    ]
    monkeypatch.setattr(export, "to_markdown", lambda *_: 1 / 0)
    crash = client.get(f"/inquiries/{INQ}/export.md")
    assert crash.status_code == 500 and "ZeroDivision" not in crash.text
    for response in [*responses, crash]:
        for name, value in security.HEADERS.items():
            assert response.headers[name] == value, (response.url, response.status_code)


def test_request_size_cannot_be_lied_about(client):
    for headers in (
        {"content-length": str(security.MAX_BODY_BYTES + 1)},
        {"content-length": "-1"},
        {"content-length": "1e3"},
        {"transfer-encoding": "chunked"},
    ):
        response = client.post("/inquiries", headers=headers, content=b"a")
        assert response.status_code in (411, 413), headers


def test_uploads_never_reach_a_temporary_file(client, monkeypatch):
    def refuse(*_, **__):
        raise AssertionError("an upload was written to disk")

    monkeypatch.setattr(tempfile, "TemporaryFile", refuse)
    response = client.post(
        f"/documents/{DOC}/check",
        data={"token": client.app.state.token},
        files={"file": ("../../x<script>", b"x" * 3_000_000)},
    )
    assert response.status_code == 200
    assert "x<script>" not in response.text and "differs" in response.text


# XSS


class Markup(HTMLParser):
    """Collects what a browser would act on."""

    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "img", "iframe", "object", "embed", "svg", "base", "meta"):
            if not (tag == "meta" and dict(attrs).get("charset")) and dict(attrs).get("name") != "viewport":
                self.found.append(tag)
        for name, value in attrs:
            if name.startswith("on") or name == "style":
                self.found.append(name)
            if name in ("href", "src", "action") and not re.match(r"/(?!/)|#|https?://", value):
                self.found.append(value)


def assert_inert(response):
    parser = Markup()
    parser.feed(response.text)
    assert parser.found == [], (str(response.url), parser.found)


def test_hostile_text_in_every_field_stays_text(client, root):
    url = "https://e.example/&quot;onmouseover=alert(1)//"
    store.save_record(root, Document(
        id=OTHER_DOC, title=XSS, url=url, source_id=XSS, publisher=XSS, notes=XSS, date="2000"))
    store.save_record(root, Inquiry(
        id="inq-" + "e" * 16, title=XSS, note=XSS, conclusion=XSS, where=XSS, withdrawn=True,
        when=When(start="2000"),
        exhibits=[Exhibit(letter="A", target=OTHER_DOC, part=XSS),
                  Exhibit(letter="B", target=INQ, part=XSS)],
        lines=[Line(id="ln-00000000", question=XSS, answer=XSS, exhibits=["A", "Z"])],
        comments=[Comment(id="cm-00000000", by=XSS, text=XSS),
                  Comment(id="cm-00000001", line="ln-00000000", by=XSS, text=XSS)],
    ))
    (root / "collection.toml").write_text(
        f"format = 1\ntitle = '''{XSS}'''\nnote = '''{XSS}'''\n", encoding="utf-8")
    with contextlib.suppress(OSError):  # Windows cannot make this name
        (root / "documents" / "<img src=x onerror=alert(1)>.toml").write_text("x", encoding="utf-8")
    (root / "documents" / f"doc-{'9' * 16}.toml").write_text(
        'title = "t"\n"<script>" = 1\n', encoding="utf-8")
    inquiry = "/inquiries/inq-" + "e" * 16
    for path in ("/", "/documents", f"/documents/{OTHER_DOC}", "/timeline", "/import", inquiry,
                 inquiry + "/edit", f"/inquiries/{INQ}/edit", "/<script>"):
        response = client.get(path)
        assert_inert(response)
        assert "<script" not in response.text, path
    preview = client.post(
        "/import", data={"token": client.app.state.token},
        files={"file": ("a.zip", transfer.export_zip(root))})
    assert_inert(preview)


@pytest.mark.parametrize("name", ["<script>alert(1)</script>", "documents/<b>.toml"])
def test_hostile_zip_names_are_escaped_on_the_error_page(client, name):
    response = client.post(
        "/import", data={"token": client.app.state.token},
        files={"file": ("a.zip", make_zip((name, "x")))})
    assert response.status_code == 400
    assert "<script>" not in response.text and "<b>" not in response.text


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)",
        "java\tscript:alert(1)", "&#106;avascript:alert(1)", "data:text/html,<script>",
        "DATA:text/html,x", "vbscript:x", "file:///etc/passwd", "//evil.example", "/local",
        "HtTp://e.example", "https://e.example/a b", "https://e.example/\"x",
        "https://e.example\njavascript:x", "https://e.example/\\x", "https://e.example/<x>",
    ],
)
def test_only_plain_web_addresses_are_accepted(url):
    with pytest.raises(ValueError):
        Document(id=DOC, title="t", url=url)


@pytest.mark.parametrize("char", ["\x00", "\x1b", "\x7f", "\u202e"])
def test_url_refuses_control_characters(char):
    with pytest.raises(ValueError):
        Document(id=DOC, title="t", url=f"https://e.example/{char}")


@pytest.mark.parametrize(
    "text",
    [
        "<script>alert(1)</script>", "[x](javascript:alert(1))", "![x](https://evil.example/p)",
        "<javascript:alert(1)>", "[x]: javascript:alert(1)\n\n[x]", "```\n<img src=x>\n```",
        "&lt;script&gt; &#60;b&#62;", "\\<b>", "www.evil.example https://evil.example",
        "a@evil.example", "# h\n===\n> q\n    <b>", "`<b>`", "<!-- hide", "a\u2028<b>",
    ],
)
def test_markdown_export_neutralises_text(root, text):
    markdown_it = pytest.importorskip("markdown_it")
    one_line = text.replace("\n", " ")
    store.save_record(root, Document(id=OTHER_DOC, title=one_line, source_id=one_line))
    store.save_record(root, Inquiry(
        id="inq-" + "e" * 16, title=one_line, note=text, conclusion=text, where=one_line,
        exhibits=[Exhibit(letter="A", target=OTHER_DOC, part=text)],
        lines=[Line(id="ln-00000000", question=text, answer=text)],
        comments=[Comment(id="cm-00000000", by=one_line, text=text)],
    ))
    markdown = export.to_markdown(store.load_collection(root), "inq-" + "e" * 16)
    html = markdown_it.MarkdownIt("commonmark", {"html": True}).render(markdown)
    tags = set(re.findall(r"<([a-zA-Z!][^\s/>]*)", html))
    assert tags <= {"h1", "h2", "p", "ul", "ol", "li", "strong"}, (tags, html)


def test_download_names_come_from_ids_only(client):
    """Plain lower-case letters and digits of the title, then the id. Nothing else gets through."""
    inquiry = store.load_collection(client.app.state.root).inquiries[INQ]
    inquiry.title = 'Ab "c"; ../é\u202e.exe'
    store.save_record(client.app.state.root, inquiry)
    for ending in ("md", "zip"):
        disposition = client.get(f"/inquiries/{INQ}/export.{ending}").headers["content-disposition"]
        assert disposition == f'attachment; filename="ab-c-exe-{INQ}.{ending}"'
