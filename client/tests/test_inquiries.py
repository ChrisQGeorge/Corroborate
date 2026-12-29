from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from corroborate import store
from corroborate.model import Document, Inquiry
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"
DOC = "doc-" + "1" * 16
FIRST = "inq-" + "1" * 16
SECOND = "inq-" + "2" * 16
RULE = "Do not try to identify a redacted person. They may be a victim."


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


def post(client, inquiry_id, action="", **data):
    """Send a form as the editor would, with the current revision."""
    data.setdefault("revision", str(get(client, inquiry_id).revision))
    data["token"] = client.app.state.token
    return client.post(f"/inquiries/{inquiry_id}{action}", data=data)


def read(client, inquiry_id):
    return client.get(f"/inquiries/{inquiry_id}").text


class Forms(HTMLParser):
    """What a browser would send for each form on a page, if nothing were typed."""

    def __init__(self, page):
        super().__init__()
        self.forms, self.select, self.textarea = [], "", ""
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.forms.append((a["action"], {}))
        elif tag == "input" and (a.get("type") != "checkbox" or "checked" in a):
            self.forms[-1][1].setdefault(a["name"], []).append(a.get("value") or "")
        elif tag == "textarea":
            self.textarea = a["name"]
            self.forms[-1][1][self.textarea] = [""]
        elif tag == "select":
            self.select = a["name"]
        elif tag == "option" and (self.select not in self.forms[-1][1] or "selected" in a):
            self.forms[-1][1][self.select] = [a["value"]]

    def handle_endtag(self, tag):
        if tag == "textarea":
            self.textarea = ""

    def handle_data(self, data):
        if self.textarea:
            self.forms[-1][1][self.textarea][0] += data


def test_saving_each_editor_form_unchanged_changes_nothing(client):
    post(client, FIRST, title="T & <b>", note="two\nlines", when_start="2006", where='"here"')
    post(client, SECOND, "/exhibits", target=DOC, part="p. 1")
    post(client, SECOND, "/exhibits", target=FIRST)
    post(client, SECOND, "/exhibits", target="doc-" + "7" * 16)  # not in the collection
    post(client, SECOND, "/lines", question="Who?", answer="", exhibits=["B", "Z"])
    before = get(client, SECOND)

    def editor_forms():
        return Forms(client.get(f"/inquiries/{SECOND}/edit").text).forms

    saves = [
        action for action, _ in editor_forms()
        if not action.endswith(("delete", "move", "withdraw", "comments"))
        and not action.endswith(("/exhibits", "/lines"))  # the "add" forms
    ]
    assert len(saves) == 5  # the inquiry, three exhibits, one line
    for action in saves:
        fields = dict(editor_forms())[action]  # reloaded, for the new revision
        assert client.post(action, data=fields).status_code == 200
    after = get(client, SECOND)
    ignored = {"revision", "updated"}
    assert after.model_dump(exclude=ignored) == before.model_dump(exclude=ignored)
    assert all(fields["token"] and fields["revision"] for _, fields in editor_forms())


def test_list_and_create(client):
    home = client.get("/").text
    assert "First question" in home and "badge-complete" in home
    data = {"token": client.app.state.token, "title": "Third question"}
    page = client.post("/inquiries", data=data)
    assert page.status_code == 200 and str(page.url).endswith("/edit")
    assert RULE in page.text
    assert client.get("/inquiries/inq-0000000000000000").status_code == 404


def test_broken_file_is_listed(client):
    (client.app.state.root / "inquiries" / f"inq-{'9' * 16}.toml").write_text("not = = toml", encoding="utf-8")
    assert "could not be loaded" in client.get("/").text


def test_fields_when_and_where(client):
    post(client, FIRST, title="Changed", conclusion="Yes", where="Lisbon", note="Not checked",
         when_start="2006-12", when_end="2007")
    inquiry = get(client, FIRST)
    assert (inquiry.title, inquiry.where, inquiry.when.start) == ("Changed", "Lisbon", "2006-12")
    page = read(client, FIRST)
    assert "When: 2006-12 to 2007" in page and "Not checked" in page
    post(client, FIRST, title="Changed", when_start="", when_end="")
    assert get(client, FIRST).when is None
    backwards = post(client, FIRST, title="Changed", when_start="2007", when_end="2006")
    assert backwards.status_code == 400


def test_exhibits_and_lines(client):
    post(client, FIRST, "/exhibits", target=DOC, part="page 3")
    post(client, FIRST, "/lines", question="Who signed?", answer="", exhibits=["A"])
    post(client, FIRST, "/lines", question="When?", answer="May")
    first, second = get(client, FIRST).lines
    assert first.is_gap and first.exhibits == ["A"]
    assert "Open gap." in read(client, FIRST) and "Flight log" in read(client, FIRST)

    post(client, FIRST, f"/lines/{second.id}/move", direction="up")
    post(client, FIRST, f"/lines/{second.id}/move", direction="up")  # already at the top
    assert [line.id for line in get(client, FIRST).lines] == [second.id, first.id]
    post(client, FIRST, f"/lines/{first.id}", question="Who?", answer="A clerk", exhibits=["A"])
    assert get(client, FIRST).lines[1].answer == "A clerk"

    post(client, FIRST, "/exhibits/A", target=DOC, part="page 4")
    assert get(client, FIRST).exhibits[0].part == "page 4"
    post(client, FIRST, "/exhibits/A/delete")
    # The line keeps the letter, the problem is shown, and the draft still saves.
    editor = client.get(f"/inquiries/{FIRST}/edit").text
    assert "uses exhibit A, which does not exist" in editor
    assert "Exhibit A (does not exist)" in editor
    post(client, FIRST, "/exhibits", target=DOC)
    assert [e.letter for e in get(client, FIRST).exhibits] == ["B"]
    assert "Exhibit B is not used" in read(client, FIRST)

    post(client, FIRST, f"/lines/{first.id}/delete")
    assert [line.id for line in get(client, FIRST).lines] == [second.id]
    assert post(client, FIRST, "/lines/ln-00000000/delete").status_code == 404


def test_hypothesis_and_withdrawal_reach_the_citing_inquiry(client):
    post(client, FIRST, "/lines", question="Which layer?", answer="")
    post(client, SECOND, "/exhibits", target=FIRST)
    page = read(client, SECOND)
    assert "badge-rests-on-hypothesis" in page
    named = page.split("Rests on a hypothesis:")[1].split("</p>")[0]
    assert f'<a href="/inquiries/{FIRST}">First question</a>' in named

    line = get(client, FIRST).lines[0]
    post(client, FIRST, f"/lines/{line.id}", question="Which layer?", answer="The 2006 one")
    assert "badge-complete" in read(client, SECOND)

    post(client, FIRST, "/withdraw", withdrawn="yes")
    assert "This inquiry is withdrawn." in read(client, FIRST)
    assert "Rests on a withdrawn inquiry" in read(client, SECOND)
    post(client, FIRST, "/withdraw", withdrawn="no")
    assert not get(client, FIRST).withdrawn


def test_cycles_are_refused_and_nothing_changes(client):
    post(client, SECOND, "/exhibits", target=FIRST)
    before = get(client, FIRST)
    response = post(client, FIRST, "/exhibits", target=SECOND)
    assert response.status_code == 400
    assert "would cite each other" in response.text and "Second question" in response.text
    assert post(client, FIRST, "/exhibits", target=FIRST).status_code == 400
    assert get(client, FIRST) == before


def test_comments(client):
    post(client, FIRST, "/lines", question="Who?", answer="")
    line = get(client, FIRST).lines[0]
    post(client, FIRST, "/comments", line=line.id, by="Reviewer", text="Check page 2")
    post(client, FIRST, "/comments", line="", text="General <script>")
    page = read(client, FIRST)
    assert "Reviewer: Check page 2" in page and "General &lt;script&gt;" in page
    general = get(client, FIRST).comments[1]
    post(client, FIRST, f"/comments/{general.id}/delete")
    post(client, FIRST, f"/lines/{line.id}/delete")  # takes its comment with it
    assert get(client, FIRST).comments == []


def test_stale_page_does_not_overwrite(client):
    post(client, FIRST, title="Newer")
    response = post(client, FIRST, title="Older", revision="1")
    assert response.status_code == 409
    assert get(client, FIRST).title == "Newer"
