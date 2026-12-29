import io
import stat
import zipfile

import pytest

from corroborate import model, store, transfer
from corroborate.model import Document, Exhibit, Inquiry, Line

DOC, SPARE = "doc-0123456789abcdef", "doc-fedcba9876543210"
ONE, TWO = "inq-1111111111111111", "inq-2222222222222222"
INFO, PATH = b'format = 1\ntitle = "t"\n', f"documents/{DOC}.toml"
BODY = store.dump_record(Document(id=DOC, title="d"))


def inquiry(record_id, cites, title="?") -> Inquiry:
    return Inquiry(id=record_id, title=title, exhibits=[Exhibit(letter="A", target=cites)])


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "sender"
    store.init_collection(root, "Sender")
    for record in [Document(id=DOC, title="Photo"), Document(id=SPARE, title="Not cited")]:
        store.save_record(root, record)
    store.save_record(root, inquiry(ONE, DOC))
    store.save_record(root, inquiry(TWO, ONE))
    return root


@pytest.fixture
def empty(tmp_path):
    store.init_collection(tmp_path / "receiver", "Mine")
    return tmp_path / "receiver"


def files(root) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file() and p.name != ".lock"}


def preview(root, data):
    incoming = transfer.read_zip(data)
    return incoming, transfer.plan_import(store.load_collection(root), incoming)


def bring_in(root, data, replace=()) -> list[str]:
    return transfer.apply_import(root, *preview(root, data), set(replace))


def make_zip(*entries, info=INFO) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zipped:
        for name, content in [("collection.toml", info), *entries]:
            zipped.writestr(name, content)
    return buffer.getvalue()


def as_given(name: str) -> zipfile.ZipInfo:
    """An entry with exactly this name. On Windows, ZipInfo(name) would turn \\ into /."""
    info = zipfile.ZipInfo()
    info.filename = name
    return info


def refused(data, reason):
    with pytest.raises(transfer.ImportRefused, match=reason):
        transfer.read_zip(data)


def test_round_trip_gives_identical_record_files(root, empty):
    assert len(bring_in(empty, transfer.export_zip(root))) == 4
    sent, got = files(root), files(empty)
    assert got.pop("collection.toml") != sent.pop("collection.toml")  # ours is never replaced
    assert got == sent


def test_one_inquiry_takes_only_what_it_rests_on(root, empty):
    assert set(bring_in(empty, transfer.export_zip(root, TWO))) == {DOC, ONE, TWO}
    with pytest.raises(KeyError):
        transfer.export_zip(root, "inq-9999999999999999")


def test_changes_are_shown_and_only_chosen_ones_replaced(root, empty):
    bring_in(empty, transfer.export_zip(root))
    sender = store.load_collection(root)
    line = Line(id="ln-00000001", question="Which day?", answer="The 21st.")
    store.save_record(root, sender.inquiries[ONE].model_copy(update={"lines": [line]}))
    store.save_record(root, sender.documents[DOC].model_copy(update={"title": "Better"}))
    incoming, plan = preview(empty, transfer.export_zip(root))
    assert not plan.new and set(plan.same) == {SPARE, TWO}
    change = next(c for c in plan.changed if c.id == ONE)
    assert (change.relation, change.local_revision, change.incoming_revision) == ("newer", 1, 2)
    assert ("Line 1", "", "Which day?\nAnswer: The 21st.\nExhibits: none") in change.fields

    before = files(empty)
    assert transfer.apply_import(empty, incoming, plan, set()) == []
    assert files(empty) == before
    assert transfer.apply_import(empty, incoming, plan, {ONE, SPARE}) == [ONE]
    assert store.load_collection(empty).inquiries[ONE].lines == [line]
    assert store.load_collection(empty).documents[DOC].title == "Photo"

    mine, theirs = store.load_collection(empty), store.load_collection(root)
    assert transfer.plan_import(theirs, mine).changed[0].relation == "older"
    mine.documents[DOC].revision = theirs.documents[DOC].revision
    assert transfer.plan_import(theirs, mine).changed[0].relation == "both changed"


def test_an_edit_after_the_preview_stops_the_import(root, empty):
    incoming, plan = preview(empty, transfer.export_zip(root))
    store.save_record(empty, Document(id=DOC, title="made meanwhile"))
    before = files(empty)
    with pytest.raises(transfer.ImportRefused, match="changed since"):
        transfer.apply_import(empty, incoming, plan, {DOC})
    assert files(empty) == before


def test_a_damaged_local_file_or_a_cycle_writes_nothing(root, empty):
    damaged = empty / "inquiries" / f"{TWO}.toml"
    damaged.write_text("not toml [", encoding="utf-8")
    before = files(empty)
    with pytest.raises(transfer.ImportRefused, match="damaged"):
        bring_in(empty, transfer.export_zip(root))
    assert files(empty) == before

    damaged.unlink()
    store.save_record(empty, inquiry(ONE, TWO, "Mine"))  # the sender's TWO cites ONE
    before = files(empty)
    with pytest.raises(store.CycleError):
        bring_in(empty, transfer.export_zip(root))
    assert files(empty) == before


@pytest.mark.parametrize(
    "name",
    [
        "../collection.toml", "documents/../../evil.toml", f"/{PATH}", PATH.replace("/", "\\"),
        f"C:/{PATH}", f"C:{DOC}.toml", f"documents/{DOC.upper()}.toml", "Collection.toml",
        f"Documents/{DOC}.toml", f"inquiries/{DOC}.toml", f"{PATH}\n", f"documents/x/{DOC}.toml",
        "evil/",
    ],
)  # fmt: skip
def test_unexpected_names_are_refused(name):
    refused(make_zip((as_given(name), BODY)), "not a collection file")


def entry(mode=0, method=zipfile.ZIP_DEFLATED) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(PATH)
    info.external_attr, info.compress_type = mode << 16, method
    return info


def encrypted() -> bytes:
    data = bytearray(make_zip())
    data[data.find(b"PK\x01\x02") + 8] |= 1  # the flag in the central directory
    return bytes(data)


@pytest.mark.parametrize(
    "data, reason",
    [
        (b"not a zip", "not a readable zip"),
        (make_zip((entry(stat.S_IFLNK | 0o777), "/etc/passwd")), "link or special"),
        (make_zip((entry(stat.S_IFIFO), "")), "link or special"),
        (make_zip((entry(method=zipfile.ZIP_BZIP2), BODY)), "compression"),
        (encrypted(), "encrypted"),
        (make_zip(info=b"format = 2"), "newer"),
        (make_zip(info=b"format = "), "collection.toml:"),
        (make_zip((f"documents/{SPARE}.toml", BODY)), "does not match"),
        (make_zip((PATH, BODY + b"extra = 1")), "Extra inputs"),
        (make_zip((PATH, b'url = "javascript:alert(1)"\n')), "http"),
    ],
)
def test_other_hostile_zips_are_refused(data, reason):
    refused(data, reason)


def test_missing_collection_file_and_duplicate_names():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr("documents/", "")
    refused(buffer.getvalue(), "no collection.toml")
    with pytest.warns(UserWarning):
        twice = make_zip(("collection.toml", INFO))
    refused(twice, "twice")


def test_size_limits(monkeypatch):
    refused(make_zip((PATH, b"#" * (model.MAX_FILE_BYTES + 1))), "is too large")
    data = make_zip((PATH, BODY), (f"documents/{SPARE}.toml", BODY))
    for limit, value, reason in [
        ("MAX_FILES", 2, "too many files"),
        ("MAX_TOTAL_BYTES", len(INFO) + len(BODY), "too much data"),
        ("MAX_ZIP_BYTES", len(data) - 1, "zip is too large"),
    ]:
        with monkeypatch.context() as patch:
            patch.setattr(model, limit, value)
            refused(data, reason)


def test_a_false_size_in_the_header_is_not_believed():
    data = make_zip((PATH, b"#" * 5_000_000))
    true, false = (5_000_000).to_bytes(4, "little"), (10).to_bytes(4, "little")
    refused(data.replace(true, false), "not a readable zip")


def test_damaged_bytes_never_escape_as_another_error(root):
    good = transfer.export_zip(root)
    for at in range(len(good)):
        try:
            transfer.read_zip(good[:at] + bytes([good[at] ^ 0xFF]) + good[at + 1 :])
        except transfer.ImportRefused:
            pass


@pytest.mark.parametrize("edit", ["retarget", "move comment", "reorder"])
def test_every_change_is_shown(edit):
    docs = [Document(id=DOC, title="Photo"), Document(id=SPARE, title="Photo")]
    exhibits = [Exhibit(letter="A", target=DOC), Exhibit(letter="B", target=SPARE)]
    lines = [Line(id="ln-11111111", question="a?"), Line(id="ln-22222222", question="b?")]
    comment = model.Comment(id="cm-11111111", line=lines[0].id, text="x")
    mine = Inquiry(id=ONE, title="q", exhibits=exhibits, lines=lines, comments=[comment])
    theirs = mine.model_copy(deep=True)
    if edit == "retarget":
        theirs.exhibits[0].target = SPARE
    elif edit == "move comment":
        theirs.comments[0].line = lines[1].id
    else:
        theirs.exhibits.reverse()
    records = {d.id: d for d in docs}
    local = model.Collection(documents=records, inquiries={ONE: mine})
    incoming = model.Collection(documents=records, inquiries={ONE: theirs})
    [change] = transfer.plan_import(local, incoming).changed
    assert change.fields
