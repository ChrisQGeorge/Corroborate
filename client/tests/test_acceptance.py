"""Behaviour checked from outside. Tests marked xfail record known faults; strict, so a fix shows."""

import pytest
from fastapi.testclient import TestClient

from corroborate import checks, store, transfer
from corroborate.model import Document, Exhibit, Inquiry, Line, new_id
from corroborate.web.app import create_app


def inquiry(number, *targets, **fields):
    exhibits = [Exhibit(letter=letter, target=t) for letter, t in zip("ABC", targets)]
    return Inquiry(id=iid(number), title=f"q{number}", exhibits=exhibits, **fields)


def iid(number):
    return f"inq-{number:016x}"


@pytest.fixture
def root(tmp_path):
    store.init_collection(tmp_path / "mine")
    return tmp_path / "mine"


def import_into(root, data):
    incoming = transfer.read_zip(data)
    plan = transfer.plan_import(store.load_collection(root), incoming)
    transfer.apply_import(root, incoming, plan, set())


def test_diamond_citation_is_flagged_and_cleared(root):
    gap = Line(id="ln-00000001", question="Known?")
    for record in (inquiry(4, lines=[gap]), inquiry(3, iid(4)), inquiry(2, iid(4))):
        store.write_record(root, record)
    store.write_record(root, inquiry(1, iid(2), iid(3)))
    state = checks.state_of(store.load_collection(root), iid(1))
    assert (state.label, state.hypotheses) == ("rests on hypothesis", [iid(4)])

    base = store.load_collection(root).inquiries[iid(4)]
    base.withdrawn = True
    base = store.save_record(root, base)
    assert checks.state_of(store.load_collection(root), iid(1)).label == "basis withdrawn"

    base.withdrawn, base.lines = False, []
    store.save_record(root, base)
    assert checks.state_of(store.load_collection(root), iid(1)).label == "complete"


def test_app_written_records_round_trip_byte_for_byte(root, tmp_path):
    document = Document(id=new_id("doc"), title="No", notes='Yes\n""" \\ é 😀')
    store.save_record(root, document)
    store.save_record(root, inquiry(1, document.id, conclusion="No"))
    store.init_collection(tmp_path / "theirs")
    import_into(tmp_path / "theirs", transfer.export_zip(root))
    for path in root.glob("*/*.toml"):
        assert (tmp_path / "theirs" / path.relative_to(root)).read_bytes() == path.read_bytes()


@pytest.mark.xfail(strict=True, reason="collection.toml is not imported")
def test_empty_collection_takes_the_title_licence_and_note(tmp_path):
    store.copy_sample(tmp_path / "sample")
    store.init_collection(tmp_path / "empty")
    import_into(tmp_path / "empty", transfer.export_zip(tmp_path / "sample"))
    assert store.load_collection(tmp_path / "empty").info == store.load_collection(
        tmp_path / "sample"
    ).info


@pytest.mark.xfail(strict=True, reason="a cycle made by hand blocks every inquiry save")
def test_hand_made_cycle_does_not_block_unrelated_drafts(root):
    store.write_record(root, inquiry(1, iid(2)))
    store.write_record(root, inquiry(2, iid(1)))
    store.save_record(root, inquiry(3))


@pytest.mark.xfail(strict=True, reason="members of a cycle are labelled complete")
def test_inquiry_in_a_cycle_is_not_complete(root):
    store.write_record(root, inquiry(1, iid(2)))
    store.write_record(root, inquiry(2, iid(1)))
    assert checks.state_of(store.load_collection(root), iid(1)).label != "complete"


@pytest.mark.xfail(strict=True, reason="import keeps a revision an open page already holds")
def test_page_opened_before_an_import_cannot_overwrite_it(root):
    local = store.save_record(root, inquiry(1, conclusion="mine"))
    theirs = local.model_copy(update={"conclusion": "from sender"})
    incoming = transfer.Collection(inquiries={theirs.id: theirs})
    plan = transfer.plan_import(store.load_collection(root), incoming)
    transfer.apply_import(root, incoming, plan, {theirs.id})
    with pytest.raises(store.StaleError):
        store.save_record(root, local.model_copy(update={"conclusion": "typed on old page"}))


@pytest.mark.xfail(strict=True, reason="text that looks like a deep TOML key gives a 500")
def test_dotted_text_does_not_crash_the_save(root):
    store.save_record(root, inquiry(1))
    app = create_app(root, 8765)
    own = "http://127.0.0.1:8765"
    client = TestClient(app, base_url=own, headers={"origin": own}, raise_server_exceptions=False)
    form = {"token": app.state.token, "revision": "1", "title": "q", "conclusion": "a\n" + "1." * 33}
    assert client.post(f"/inquiries/{iid(1)}", data=form).status_code != 500
