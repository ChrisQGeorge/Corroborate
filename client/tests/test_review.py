import base64
import getpass
import io
import re
import shutil
import socket
import zipfile

import pytest
from fastapi.testclient import TestClient

from corroborate import cli, review, signing, site, store, transfer
from corroborate.model import Document, Exhibit, Inquiry, new_id
from corroborate.web.app import create_app

PASS = "correct horse"
PEOPLE = ("author", "ann", "ben", "eve")  # eve is on no trust list
PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    folder = tmp_path_factory.mktemp("keys")
    for name in PEOPLE:
        signing.create_key(folder / f"{name}.pem", PASS)
    return {name: signing.load_key(folder / f"{name}.pem", PASS) for name in PEOPLE}, folder


def add_inquiry(root, title, cites, conclusion="It is."):
    exhibits = [Exhibit(letter="ABC"[n], target=t.id) for n, t in enumerate(cites)]
    record = Inquiry(id=new_id("inq"), title=title, exhibits=exhibits, conclusion=conclusion)
    return store.save_record(root, record)


@pytest.fixture
def world(tmp_path, keys):
    """A collection where top cites mid, which cites base, which cites a document."""
    return World(tmp_path, keys)


class World:
    def __init__(self, tmp_path, keys):
        self.keys, self.key_folder = keys
        self.tmp, self.root = tmp_path, tmp_path / "collection"
        self.trust_path = tmp_path / "trust.toml"
        store.init_collection(self.root)
        document = Document(id=new_id("doc"), title="Paper", url="https://example.org/1")
        self.doc = store.save_record(self.root, document)
        self.base = add_inquiry(self.root, "Base", [self.doc])
        self.mid = add_inquiry(self.root, "Mid", [self.base])
        self.top = add_inquiry(self.root, "Top", [self.mid])
        self.trust("author", "ann", "ben")

    def trust(self, *names):
        keys = "".join(f'[[key]]\npublic = "{self.public(n)}"\n' for n in names)
        self.trust_path.write_text(f'format = 1\ntitle = "S"\nlicence = "L"\n{keys}')

    def public(self, name):
        return signing.public_hex(self.keys[name])

    def sign(self, name, kind, record, submission=None):
        return review.add_statement(self.root, kind, record.id, self.keys[name], submission)

    def approve(self, record):
        self.sign("author", "submit", record)
        self.sign("ann", "approve", record)
        self.sign("ben", "approve", record)

    def edit(self, record, **changes):
        now = store.load_collection(self.root).records[record.id]
        return store.save_record(self.root, now.model_copy(update=changes))

    def verdicts(self):
        trust = review.load_trust(self.trust_path, self.root)
        return review.judge(self.root, store.load_collection(self.root), trust)

    def reason(self, record):
        return self.verdicts()[record.id].reason


def test_two_approvals_from_different_trusted_keys(world):
    base = world.base
    assert world.reason(base) == "no submission"
    world.sign("author", "submit", base)
    assert world.reason(base) == "needs 2 more approval(s)"
    world.sign("ann", "approve", base)
    world.sign("ann", "approve", base)  # the same key again
    world.sign("eve", "approve", base)  # not trusted
    assert world.reason(base) == "needs 1 more approval(s)"
    world.sign("ben", "approve", base)
    verdict = world.verdicts()[base.id]
    assert verdict.reason == ""
    assert verdict.approvers == sorted([world.public("ann"), world.public("ben")])


def test_an_author_cannot_approve(world):
    base = world.base
    world.sign("author", "submit", base)
    with pytest.raises(store.StoreError, match="cannot approve"):
        world.sign("author", "approve", base)
    # Somebody else submits the same text: the real author still does not count,
    # even with an approval placed by hand.
    other = world.sign("eve", "submit", base)
    eves = signing.submission_id(signing.read_statement((world.root / other).read_bytes()))
    with pytest.raises(store.StoreError, match="Choose a submission"):
        world.sign("ann", "approve", base)
    records = review.reviewed(world.root, store.load_collection(world.root), base.id)
    forged = signing.Statement("approve", base.id, eves, records, world.public("author"))
    data = signing.sign(forged, world.keys["author"])
    (world.root / "signatures" / base.id / signing.file_name(data)).write_bytes(data)
    world.sign("ann", "approve", base, eves)
    assert world.reason(base) == "needs 1 more approval(s)"


def test_statements_do_not_move(world):
    world.approve(world.base)
    other = add_inquiry(world.root, "Other", [world.doc])
    world.sign("author", "submit", other)
    folder = world.root / "signatures" / other.id
    for path in (world.root / "signatures" / world.base.id).iterdir():
        shutil.copy(path, folder)
    assert world.reason(other).startswith("bad signature file")


def test_damaged_or_stray_file_unpublishes(world):
    world.approve(world.base)
    path = world.root / "signatures" / world.base.id / f"{'0' * 64}.sig"
    path.write_text("broken")
    assert path.name in world.reason(world.base)
    path.unlink()
    path.symlink_to(world.trust_path)
    assert world.reason(world.base).startswith("bad signature file")


@pytest.mark.parametrize("target, change", [
    ("base", {"conclusion": "It is not."}),
    ("base", {"note": "new"}),
    ("doc", {"url": "https://example.org/2"}),
    ("doc", {"sha256": "a" * 64}),
])
def test_changing_anything_cited_voids_approval(world, target, change):
    for record in (world.base, world.mid, world.top):
        world.approve(record)
    assert not any(v.reason for v in world.verdicts().values())
    world.edit(getattr(world, target), **change)
    assert all(v.reason for v in world.verdicts().values())


def test_hand_formatted_file_cannot_be_signed(world):
    path = store.record_path(world.root, world.doc.id)
    path.write_bytes(path.read_bytes() + b"# a comment\n")
    with pytest.raises(store.StoreError, match="save it once"):
        world.sign("author", "submit", world.base)


@pytest.mark.parametrize("first", ["send-back", "approve"])
def test_a_send_back_blocks_that_content(world, first):
    base = world.base
    world.sign("author", "submit", base)
    if first == "send-back":
        world.sign("ann", "send-back", base)
    world.sign("ann", "approve", base)
    world.sign("ben", "approve", base)
    if first == "approve":
        world.sign("author", "send-back", base)
    assert world.reason(base) == "sent back"
    world.sign("author", "submit", base)
    assert world.reason(base) == "sent back"
    world.approve(world.edit(base, note="Fixed."))
    assert world.reason(base) == ""


def test_what_cites_an_unpublished_inquiry_waits(world):
    world.approve(world.top)
    world.approve(world.mid)
    assert world.reason(world.mid) == f"waiting on {world.base.id}"
    assert world.reason(world.top) == f"waiting on {world.mid.id}"
    world.approve(world.base)
    assert not any(v.reason for v in world.verdicts().values())


def test_a_citation_circle_does_not_hang(world):
    path = store.record_path(world.root, world.base.id)
    exhibits = [*world.base.exhibits, Exhibit(letter="B", target=world.top.id)]
    path.write_bytes(store.dump_record(world.base.model_copy(update={"exhibits": exhibits})))
    for record in (world.base, world.mid):
        world.approve(record)
    assert world.reason(world.mid) == f"waiting on {world.base.id}"
    assert world.reason(world.base) == f"waiting on {world.top.id}"


def test_removing_a_key_unpublishes_on_the_next_build(world):
    out = world.tmp / "site"
    for record in (world.base, world.mid):
        world.approve(record)
    site.build(world.root, out, world.trust_path, preview=False)
    (out / "robots.txt").write_text("mine")
    assert (out / f"inquiries/{world.mid.id}.html").exists()
    world.trust("author", "ann")
    site.build(world.root, out, world.trust_path, preview=False)
    assert not list(out.glob("*/*.html")) and (out / "robots.txt").exists()
    with zipfile.ZipFile(out / "collection.zip") as zipped:
        assert zipped.namelist() == ["collection.toml"]


def test_download_imports_and_agrees_with_the_site(world):
    out = world.tmp / "site"
    world.approve(world.base)
    world.sign("eve", "approve", world.base)
    site.build(world.root, out, world.trust_path, preview=False)
    data = (out / "collection.zip").read_bytes()
    incoming = transfer.read_zip(data)
    assert len(incoming.signatures) == 3  # not eve's
    copy = world.tmp / "copy"
    store.init_collection(copy)
    trust_before = world.trust_path.read_bytes()
    plan = transfer.plan_import(transfer.load_local(copy), incoming)
    transfer.apply_import(copy, incoming, plan, set())
    for record in (world.base, world.doc):
        mine, theirs = store.record_path(world.root, record.id), store.record_path(copy, record.id)
        assert mine.read_bytes() == theirs.read_bytes()
    trust = review.load_trust(world.trust_path, copy)
    assert review.judge(copy, store.load_collection(copy), trust)[world.base.id].reason == ""
    assert world.trust_path.read_bytes() == trust_before
    assert transfer.plan_import(transfer.load_local(copy), incoming).signatures == []


def test_a_signed_copy_that_only_differs_in_save_date_is_offered(world):
    copy = world.tmp / "copy"
    shutil.copytree(world.root, copy)
    resaved = world.edit(world.base)  # same words, new revision
    world.sign("author", "submit", resaved)
    incoming = transfer.read_zip(transfer.export_zip(world.root, resaved.id))
    plan = transfer.plan_import(transfer.load_local(copy), incoming)
    assert [c.id for c in plan.changed] == [resaved.id]
    transfer.apply_import(copy, incoming, plan, {resaved.id})
    review.add_statement(copy, "approve", resaved.id, world.keys["ann"])


@pytest.mark.parametrize(
    "name",
    [
        "signatures/x.sig",
        "signatures/inq-1111111111111111/key.pem",
        f"signatures/inq-1111111111111111/{'0' * 64}.sig",
        None,  # a good statement under another inquiry's folder
    ],
)
def test_bad_signature_entries_refuse_the_whole_zip(world, name):
    good = world.sign("author", "submit", world.base)
    data = (world.root / good).read_bytes()
    name = name or good.replace(world.base.id, world.mid.id)
    buffer = io.BytesIO(transfer.export_zip(world.root))
    with zipfile.ZipFile(buffer, "a") as zipped:
        zipped.writestr(name, data if "key.pem" not in name else b"secret")
    with pytest.raises(transfer.ImportRefused):
        transfer.read_zip(buffer.getvalue())


def test_no_signatures_no_new_entries_and_no_key_material(world):
    def names():
        with zipfile.ZipFile(io.BytesIO(transfer.export_zip(world.root))) as zipped:
            assert all(b"PRIVATE KEY" not in zipped.read(n) for n in zipped.namelist())
            return zipped.namelist()

    assert not [n for n in names() if n.startswith("signatures")]
    world.approve(world.base)
    assert len([n for n in names() if n.startswith("signatures")]) == 3


def test_commands_without_a_network(world, monkeypatch, capsys):
    def no_network(*args, **kwargs):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    monkeypatch.setattr(getpass, "getpass", lambda prompt: PASS)
    key = world.tmp / "keys" / "key.pem"
    assert cli.main(["keygen", "--key", str(key)]) == 0
    public = re.search('public = "([0-9a-f]{64})"', capsys.readouterr().out)[1]
    assert public == signing.public_hex(signing.load_key(key, PASS))
    assert cli.main(["keygen", "--key", str(key)]) == 1

    where = ["--collection", str(world.root)]
    sign = ["sign", "submit", world.base.id, *where, "--key", str(key)]
    assert cli.main(sign) == 0
    assert f"documents/{world.doc.id}.toml  Paper" in capsys.readouterr().out
    trust = ["--trust", str(world.trust_path)]
    assert cli.main(["check", world.base.id, *where, *trust]) == 1
    assert "needs 2 more" in capsys.readouterr().out
    for name in ("ann", "ben"):
        world.sign(name, "approve", world.base)
    assert cli.main(["check", world.base.id, *where, *trust]) == 0
    assert world.public("ann")[:16] in capsys.readouterr().out
    assert cli.main(["check", "inq-0000000000000000", *where, *trust]) == 2
    assert cli.main(["check", *where, "--trust", str(world.tmp / "none")]) == 2
    out = ["--out", str(world.tmp / "site")]
    assert cli.main(["site", *where, *trust, *out]) == 0


def test_signing_in_the_browser(world):
    app = create_app(world.root, PORT)
    app.state.key = world.tmp / "no-key"
    client = TestClient(app, base_url=OWN, headers={"origin": OWN})
    url = f"/inquiries/{world.base.id}/reviews"
    assert "corroborate keygen" in client.get(url).text
    assert url in client.get(f"/inquiries/{world.base.id}").text

    def post(name, action, **fields):
        app.state.key = world.key_folder / f"{name}.pem"
        page = client.get(url).text
        shown = re.search('name="reviewed" value="([0-9a-f]+)"', page)[1]
        form = {"token": app.state.token, "action": action, "passphrase": PASS, "reviewed": shown}
        return client.post(url, data={**form, **fields}, follow_redirects=False)

    assert post("author", "submit").status_code == 303
    assert post("ann", "approve").status_code == 303
    assert post("ben", "send-back").status_code == 303
    assert world.reason(world.base) == "sent back"
    assert "send-back, key" in client.get(url).text

    wrong = post("ann", "approve", passphrase="not the passphrase")
    assert wrong.status_code == 400 and "Wrong passphrase." in wrong.text
    assert "not the passphrase" not in wrong.text
    before = sorted((world.root / "signatures").rglob("*.sig"))
    assert post("ann", "approve", reviewed="0" * 64).status_code == 409
    assert post("ann", "approve", token="wrong").status_code == 403
    client.headers["origin"] = "http://evil.example"
    assert post("ann", "approve").status_code == 403
    assert sorted((world.root / "signatures").rglob("*.sig")) == before


def test_import_page_offers_new_signatures_alone(world):
    copy = world.tmp / "copy"
    shutil.copytree(world.root, copy)
    world.sign("author", "submit", world.base)
    app = create_app(copy, PORT)
    client = TestClient(app, base_url=OWN, headers={"origin": OWN})
    form = {"token": app.state.token}
    upload = {"file": ("a.zip", transfer.export_zip(world.root), "application/zip")}
    page = client.post("/import", data=form, files=upload).text
    assert "New signatures (1)" in page and "<button>Import</button>" in page
    form["import_id"] = re.search('name="import_id" value="([0-9a-f]+)"', page)[1]
    assert "Signatures added: 1." in client.post("/import/apply", data=form).text
    assert len(list(copy.glob("signatures/*/*.sig"))) == 1


def test_send_back_survives_a_save_that_changes_nothing(world):
    world.sign("author", "submit", world.base)
    world.sign("ann", "send-back", world.base)
    for record in (world.base, world.doc):  # the Save button, nothing typed
        world.edit(record)
    world.sign("author", "submit", world.base)
    world.sign("ann", "approve", world.base)
    world.sign("ben", "approve", world.base)
    assert world.reason(world.base) == "sent back"


def test_download_keeps_earlier_authors(world):
    world.trust("author", "ann", "ben", "eve")
    world.sign("eve", "submit", world.base)
    world.edit(world.base, conclusion="Changed.")
    world.approve(world.base)
    site.build(world.root, world.tmp / "out", world.trust_path, False)
    with zipfile.ZipFile(world.tmp / "out" / "collection.zip") as zipped:
        data = [zipped.read(n) for n in zipped.namelist() if n.endswith(".sig")]
    assert world.public("eve") in {signing.read_statement(d).key for d in data}


@pytest.mark.parametrize("command", ["check", "site"])
def test_hostile_collection_cannot_drive_the_terminal(world, capsys, command):
    bad = world.root / "inquiries" / f"inq-{'0' * 16}.toml"
    bad.write_text(f'id = "{bad.stem}"\ntitle = "t"\n"\\u001b[2K\\rpublished" = 1\n')
    args = [command, "--collection", str(world.root), "--trust", str(world.trust_path)]
    if command == "site":
        args += ["--out", str(world.tmp / "out")]
    cli.main(args)
    shown = capsys.readouterr()
    assert "published" in shown.err
    assert "\x1b" not in shown.out + shown.err and "\r" not in shown.out + shown.err


def test_key_file_is_slow_to_guess(tmp_path):
    signing.create_key(tmp_path / "key", PASS)
    text = (tmp_path / "key").read_text("utf-8")
    blob = base64.b64decode("".join(text.splitlines()[1:-1]))
    assert b"bcrypt" in blob and signing.KDF_ROUNDS.to_bytes(4, "big") in blob
    assert signing.KDF_ROUNDS >= 50


@pytest.mark.parametrize("bad", ["\u202e", "\u2066"])
def test_direction_overrides_are_refused(bad):
    with pytest.raises(ValueError):
        Document(id=new_id("doc"), title=f"a{bad}b")


def test_url_cannot_hide_the_host_behind_a_name():
    with pytest.raises(ValueError):
        Document(id=new_id("doc"), title="t", url="https://real.example@other.example/x")
    Document(id=new_id("doc"), title="t", url="https://example.org/@name?to=a@b")


def test_preview_will_not_replace_a_published_site(world):
    out = world.tmp / "out"
    site.build(world.root, out, world.trust_path, False)
    with pytest.raises(store.StoreError, match="published site"):
        site.build(world.root, out, world.trust_path, True)
    assert "noindex" not in (out / "index.html").read_text("utf-8")


def test_preview_says_what_publishing_would_leave_out(world):
    site.build(world.root, world.tmp / "out", world.trust_path, True)
    page = world.tmp / "out" / "inquiries" / f"{world.base.id}.html"
    assert "Would not be published: no submission" in page.read_text("utf-8")


def test_import_repairs_a_damaged_signature(world):
    world.approve(world.base)
    good = transfer.export_zip(world.root)
    path = next((world.root / "signatures" / world.base.id).iterdir())
    path.write_bytes(path.read_bytes() + b"junk")
    incoming = transfer.read_zip(good)
    plan = transfer.plan_import(transfer.load_local(world.root), incoming)
    transfer.apply_import(world.root, incoming, plan, set())
    assert not world.reason(world.base)


def test_ds_store_does_not_unpublish(world):
    world.approve(world.base)
    (world.root / "signatures" / world.base.id / ".DS_Store").write_bytes(b"x")
    assert not world.reason(world.base)


def test_sign_shows_what_it_signs_and_asks_for_no_passphrase_without_a_key(world, capsys):
    missing = ["--key", str(world.tmp / "none")]
    where = ["--collection", str(world.root)]
    assert cli.main(["sign", "submit", world.base.id, *where, *missing]) == 1
    assert "corroborate keygen" in capsys.readouterr().err


def test_signing_an_edited_copy_says_how_to_get_back(world):
    with pytest.raises(store.StoreError, match="yet.$"):
        world.sign("ann", "send-back", world.base)
    world.sign("author", "submit", world.base)
    edited = world.edit(world.base, note="A gap line added first.")
    with pytest.raises(store.StoreError, match="Replace my copy"):
        world.sign("ann", "send-back", edited)
