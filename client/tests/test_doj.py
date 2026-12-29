import pytest
from fastapi.testclient import TestClient

from corroborate import doj, store
from corroborate.web.app import create_app

PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"
LINK = "https://www.justice.gov/epstein/files/DataSet%201/EFTA00000333.pdf"


@pytest.mark.parametrize(
    "number, data_set",
    [(1, 1), (3158, 1), (3159, 2), (5586, 3), (5587, None), (5705, 4), (39023, 8),
     (39024, None), (39025, 9), (2858497, 12), (2858498, None), (0, None)],
)
def test_ranges_and_gaps(number, data_set):
    assert doj.set_of(number) == data_set
    assert bool(doj.link(f"EFTA{number:08d}")) == (data_set is not None)


@pytest.mark.parametrize(
    "source_id",
    ["", "X-1", "EFTA333", "EFTA000003330", "EFTA00000333.pdf", "EFTA00000333/../x",
     "EFTA00000333@evil.example", "EFTA0000033\u0663", "https://evil.example/EFTA00000333"],
)
def test_only_a_whole_file_number_counts(source_id):
    assert (doj.number_of(source_id), doj.link(source_id), doj.note(source_id)) == (None, "", "")


def test_the_note_says_what_was_confirmed():
    assert "This file was found" in doj.note("EFTA00000333")
    assert "Only EFTA00000333" in doj.note("EFTA00000334")
    assert "Nothing in this set" in doj.note("EFTA02205656")
    assert doj.note("EFTA00005600").startswith("No link")


def test_saving_fills_the_link_but_never_replaces_a_typed_one(tmp_path):
    store.init_collection(tmp_path)
    app = create_app(tmp_path, PORT)
    client = TestClient(app, base_url=OWN, headers={"origin": OWN})

    def save(path, **fields):
        fields = {"token": app.state.token, "title": "t", **fields}
        return client.post(path, data=fields, follow_redirects=False)

    path = save("/documents", source_id="EFTA00000333").headers["location"]

    def change(**fields):
        [document] = store.load_collection(tmp_path).documents.values()
        save(path, version=store.version_of(document), **fields)
        return store.load_collection(tmp_path).documents[document.id].url

    assert change(source_id="EFTA00000333", url=LINK) == LINK
    # An address in the box is never changed: it may be one the user typed.
    assert change(source_id="EFTA00003159", url=LINK) == LINK
    assert "not the one for this number" in client.get(path).text
    assert change(source_id="EFTA00003159", url="").endswith("DataSet%202/EFTA00003159.pdf")
    assert change(source_id="EFTA00005600", url="") == ""
    assert "No link" in client.get(path).text
    typed = "https://example.org/mine"
    assert change(source_id="EFTA00000333", url=typed) == typed


@pytest.mark.parametrize("new_id", ["", "EFTA00003159"])
def test_a_typed_address_like_ours_survives_a_change_of_number(tmp_path, new_id):
    store.init_collection(tmp_path)
    app = create_app(tmp_path, PORT)
    client = TestClient(app, base_url=OWN, headers={"origin": OWN})
    typed = doj.link("EFTA00000333")
    data = {"token": app.state.token, "title": "t", "source_id": "EFTA00000333", "url": typed}
    path = client.post("/documents", data=data, follow_redirects=False).headers["location"]
    [document] = store.load_collection(tmp_path).documents.values()
    data |= {"source_id": new_id, "version": store.version_of(document)}
    client.post(path, data=data)
    [document] = store.load_collection(tmp_path).documents.values()
    assert (document.source_id, document.url) == (new_id, typed)


def test_the_doj_question_never_sits_above_typed_text(tmp_path):
    """Answering it reloads the page, which would empty the editor or the refused form."""
    store.init_collection(tmp_path)
    app = create_app(tmp_path, PORT, settings=tmp_path / "settings.toml")
    client = TestClient(app, base_url=OWN, headers={"origin": OWN})
    app.state.fetcher.waiting.add("doc-0123456789abcdef")
    token = app.state.token
    created = client.post("/inquiries", data={"token": token, "title": "q"})
    question = "Get file hashes from the US Department of Justice?"
    assert str(created.url).endswith("/edit") and question not in created.text
    assert question not in client.post("/inquiries", data={"token": token, "title": ""}).text
    assert question in client.get("/").text
