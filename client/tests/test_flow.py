"""The whole path through the pages: write, cite, fill, withdraw, export and import."""

import io
import re
import socket
import zipfile

from fastapi.testclient import TestClient

from corroborate import store
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"


class Browser:
    """Does what a person does: opens a page, then sends one of its forms."""

    def __init__(self, client):
        self.client = client

    def get(self, path):
        response = self.client.get(path)
        assert response.status_code == 200, response.text
        return response

    def post(self, page, path, data=None, files=None):
        """Sends the token and version found on `page`. Returns where we end up."""
        text = self.get(page).text
        fields = {"token": re.search(r'name="token" value="([^"]+)"', text)[1]}
        if version := re.search(r'name="version" value="([0-9a-f]+)"', text):
            fields["version"] = version[1]
        response = self.client.post(path, data={**fields, **(data or {})}, files=files)
        assert response.status_code == 200, response.text
        return response


def created_id(response, kind):
    return re.search(rf"/{kind}/([a-z]+-[0-9a-f]+)", str(response.url))[1]


def add_inquiry(browser, title, cites, answer, when):
    """An inquiry with one exhibit, one line and a conclusion. Returns its id."""
    inquiry_id = created_id(browser.post("/", "/inquiries", {"title": title}), "inquiries")
    edit = f"/inquiries/{inquiry_id}/edit"
    path = f"/inquiries/{inquiry_id}"
    browser.post(edit, path, {"title": title, "conclusion": "It is.", "when_start": when})
    browser.post(edit, path, {"new_target": cites, "new_part": "page 1"})
    line = {"new_question": "Is it so?", "new_answer": answer, "new_exhibits": "A"}
    browser.post(edit, path, line)
    return inquiry_id


def records(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.glob("*/*.toml")}


def walk(browser, other, root, other_root):
    """`browser` works on the collection in `root`; `other` starts with an empty one."""
    documents = []
    for title in ("Flight log", "Photograph", "Letter"):
        form = {"title": title, "url": "https://example.org/source"}
        documents.append(created_id(browser.post("/documents", "/documents", form), "documents"))

    first = add_inquiry(browser, "Where was it?", documents[0], answer="", when="2006")
    second = add_inquiry(browser, "Who was there?", first, answer="Yes", when="2007")
    second_page = f"/inquiries/{second}"
    page = browser.get(second_page).text
    assert "badge-rests-on-hypothesis" in page and "Where was it?" in page

    edit = f"/inquiries/{first}/edit"
    line_id = re.search(r'id="(ln-[0-9a-f]+)"', browser.get(edit).text)[1]
    filled = {f"question-{line_id}": "Is it so?", f"answer-{line_id}": "Yes",
              f"exhibits-{line_id}": "A"}
    browser.post(edit, f"/inquiries/{first}", filled)
    assert "badge-complete" in browser.get(second_page).text

    browser.post(edit, f"/inquiries/{first}", {"action": "withdraw"})
    assert "badge-basis-withdrawn" in browser.get(second_page).text
    assert len(records(root)) == 5  # nothing was deleted

    timeline = browser.get("/timeline").text
    assert timeline.index("Where was it?") < timeline.index("Who was there?")
    assert f'href="{second_page}"' in timeline

    markdown = browser.get(f"{second_page}/export.md").text
    assert "Who was there?" in markdown and "Where was it?" in markdown

    one = browser.get(f"{second_page}/export.zip").content
    names = zipfile.ZipFile(io.BytesIO(one)).namelist()
    assert f"inquiries/{first}.toml" in names and f"documents/{documents[0]}.toml" in names

    everything = browser.get("/export.zip").content
    upload = {"file": ("collection.zip", everything, "application/zip")}
    preview = other.post("/import", "/import", files=upload).text
    import_id = re.search(r'name="import_id" value="([0-9a-f]+)"', preview)[1]
    done = other.post("/import", "/import/apply", {"import_id": import_id})
    assert "Added: 5." in done.text
    assert records(other_root) == records(root)
    assert "badge-basis-withdrawn" in other.get(second_page).text


def test_the_whole_path_stays_on_this_computer(tmp_path, monkeypatch):
    real_connect = socket.socket.connect

    def loopback_only(sock, address):
        if isinstance(address, tuple):
            assert address[0] in ("127.0.0.1", "::1"), f"outbound connection to {address}"
        return real_connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    browsers, roots = [], []
    for name in ("mine", "theirs"):
        roots.append(tmp_path / name)
        store.init_collection(roots[-1])
        app = create_app(roots[-1], PORT)
        browsers.append(Browser(TestClient(app, base_url=OWN, headers={"origin": OWN})))
    walk(*browsers, *roots)
