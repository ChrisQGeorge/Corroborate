from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from corroborate import store
from corroborate.model import Document, Exhibit, Inquiry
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


def post(client, inquiry_id, action="save", **data):
    """Press an editor button with these fields filled in, from an up-to-date page."""
    data.setdefault("version", store.version_of(get(client, inquiry_id)))
    data.update(token=client.app.state.token, action=action)
    return client.post(f"/inquiries/{inquiry_id}", data=data)


def read(client, inquiry_id):
    return client.get(f"/inquiries/{inquiry_id}").text


class Forms(HTMLParser):
    """What a browser would send for each form on a page, if nothing were typed."""

    # An option is sent if it is the first in its list, or a later one marked selected.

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


def test_saving_the_editor_unchanged_changes_nothing(client):
    post(client, FIRST, title="T & <b>", note="two\nlines", when_start="2006", where='"here"')
    post(client, SECOND, new_target=DOC, new_part="p. 1")
    post(client, SECOND, new_target=FIRST)
    post(client, SECOND, new_target="doc-" + "7" * 16)  # not in the collection
    post(client, SECOND, new_question="Who?", new_exhibits=["B", "Z"])
    post(client, SECOND, comment_text="Why?", comment_by="R")
    before = get(client, SECOND)

    forms = Forms(client.get(f"/inquiries/{SECOND}/edit").text).forms
    assert [action for action, _ in forms] == [f"/inquiries/{SECOND}"]  # one form, one save
    action, fields = forms[0]
    assert client.post(action, data=fields | {"action": "save"}).status_code == 200
    after = get(client, SECOND)
    ignored = {"revision", "updated"}
    assert after.model_dump(exclude=ignored) == before.model_dump(exclude=ignored)


def test_every_button_keeps_what_was_typed(client):
    post(client, FIRST, new_target=DOC)
    post(client, FIRST, new_question="Who?")
    line = get(client, FIRST).lines[0]
    typed = {"conclusion": "Typed, not yet saved", "new_target": DOC, f"question-{line.id}": "Whom?"}
    post(client, FIRST, "delete-exhibit:A", **typed)
    inquiry = get(client, FIRST)
    assert inquiry.conclusion == "Typed, not yet saved"
    assert inquiry.lines[0].question == "Whom?"
    assert [e.letter for e in inquiry.exhibits] == ["B"]


def test_delete_an_inquiry_only_when_nothing_cites_it(client):
    post(client, SECOND, new_target=FIRST)
    assert post(client, FIRST, "delete-inquiry").status_code == 400
    assert post(client, SECOND, "delete-inquiry").status_code == 200
    assert post(client, FIRST, "delete-inquiry").status_code == 200
    assert store.load_collection(client.app.state.root).inquiries == {}


def test_errors_are_in_plain_words(client):
    data = {"token": client.app.state.token, "title": ""}
    page = client.post("/inquiries", data=data, headers={"referer": OWN + "/"}).text
    assert "Title: cannot be empty" in page
    backwards = post(client, FIRST, when_start="2007", when_end="2006").text
    assert ">end is before start<" in backwards
    elsewhere = client.post("/inquiries", data=data, headers={"referer": "http://evil.example/"})
    assert "evil.example" not in elsewhere.text


def test_list_and_create(client):
    home = client.get("/").text
    assert "First question" in home and "badge-unfinished" in home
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
    post(client, FIRST, new_target=DOC, new_part="page 3")
    post(client, FIRST, new_question="Who signed?", new_exhibits=["A"])
    post(client, FIRST, new_question="When?", new_answer="May")
    first, second = get(client, FIRST).lines
    assert first.is_gap and first.exhibits == ["A"]
    assert "Open gap." in read(client, FIRST) and "Flight log" in read(client, FIRST)

    post(client, FIRST, f"move-up:{second.id}")
    post(client, FIRST, f"move-up:{second.id}")  # already at the top
    assert [line.id for line in get(client, FIRST).lines] == [second.id, first.id]
    post(client, FIRST, **{f"question-{first.id}": "Who?", f"answer-{first.id}": "A clerk",
                           f"exhibits-{first.id}": "A"})
    assert get(client, FIRST).lines[1].answer == "A clerk"

    post(client, FIRST, **{"part-A": "page 4"})
    assert get(client, FIRST).exhibits[0].part == "page 4"
    post(client, FIRST, "delete-exhibit:A")
    # The line keeps the letter, the problem is shown, and the draft still saves.
    editor = client.get(f"/inquiries/{FIRST}/edit").text
    assert "uses exhibit A, which does not exist" in editor
    assert "Exhibit A (does not exist)" in editor
    post(client, FIRST, new_target=DOC)
    assert [e.letter for e in get(client, FIRST).exhibits] == ["B"]
    assert "Exhibit B is not used" in read(client, FIRST)

    post(client, FIRST, f"delete-line:{first.id}")
    assert [line.id for line in get(client, FIRST).lines] == [second.id]
    assert post(client, FIRST, "delete-line:ln-00000000").status_code == 404


def test_hypothesis_and_withdrawal_reach_the_citing_inquiry(client):
    post(client, FIRST, conclusion="Yes", new_question="Which layer?")
    post(client, SECOND, conclusion="So", new_target=FIRST)
    page = read(client, SECOND)
    assert "badge-rests-on-hypothesis" in page
    named = page.split("Rests on a hypothesis:")[1].split("</p>")[0]
    assert f'<a href="/inquiries/{FIRST}">First question</a>' in named

    line = get(client, FIRST).lines[0]
    post(client, FIRST, **{f"question-{line.id}": "Which layer?", f"answer-{line.id}": "The 2006 one"})
    assert "badge-complete" in read(client, SECOND)

    post(client, FIRST, "withdraw")
    assert "This inquiry is withdrawn." in read(client, FIRST)
    assert "Rests on a withdrawn inquiry" in read(client, SECOND)
    post(client, FIRST, "restore")
    assert not get(client, FIRST).withdrawn


def test_cycles_are_refused_and_nothing_changes(client):
    post(client, SECOND, new_target=FIRST)
    before = get(client, FIRST)
    response = post(client, FIRST, new_target=SECOND)
    assert response.status_code == 400
    assert "would cite each other" in response.text and "Second question" in response.text
    assert post(client, FIRST, new_target=FIRST).status_code == 400
    assert get(client, FIRST) == before
    # Neither choice is offered in the first place.
    editor = client.get(f"/inquiries/{FIRST}/edit").text
    assert f'<option value="{SECOND}"' not in editor


def test_comments(client):
    post(client, FIRST, new_question="Who?")
    line = get(client, FIRST).lines[0]
    post(client, FIRST, comment_line=line.id, comment_by="Reviewer", comment_text="Check page 2")
    post(client, FIRST, comment_text="General <script>")
    page = read(client, FIRST)
    assert "Reviewer: Check page 2" in page and "General &lt;script&gt;" in page
    general = get(client, FIRST).comments[1]
    post(client, FIRST, f"delete-comment:{general.id}")
    post(client, FIRST, f"delete-line:{line.id}")  # takes its comment with it
    assert get(client, FIRST).comments == []


def test_stale_page_does_not_overwrite(client):
    old = store.version_of(get(client, FIRST))
    post(client, FIRST, title="Newer")
    response = post(client, FIRST, title="Older", version=old)
    assert response.status_code == 409
    assert get(client, FIRST).title == "Newer"


def test_only_a_stale_page_offers_to_reload(client):
    token = {"token": client.app.state.token}
    client.headers["referer"] = f"{OWN}/inquiries/{FIRST}/edit"
    refused = client.post("/inquiries", data={**token, "title": ""})
    assert refused.status_code == 400 and "Reload the page" not in refused.text
    stale = client.post(f"/inquiries/{FIRST}", data={**token, "version": "old"})
    assert stale.status_code == 409 and "Reload the page" in stale.text


def test_tick_boxes_say_which_exhibit_they_mean(client, tmp_path):
    exhibit = Exhibit(letter="A", target=DOC, part="page 2")
    store.save_record(tmp_path, Inquiry(id="inq-3333333333333333", title="Citer", exhibits=[exhibit]))
    editor = client.get("/inquiries/inq-3333333333333333/edit").text
    assert "Exhibit A:\n        Flight log" in editor and "(page 2)" in editor


def test_a_refused_delete_says_who_cites_it(client, tmp_path):
    exhibit = Exhibit(letter="A", target=DOC, part="page 2")
    store.save_record(tmp_path, Inquiry(id="inq-3333333333333333", title="Citer", exhibits=[exhibit]))
    version = store.version_of(store.load_collection(tmp_path).documents[DOC])
    with pytest.raises(store.StoreError, match="cited by “Citer”"):
        store.delete_record(tmp_path, DOC, version)
