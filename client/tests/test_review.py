import io
import re
import shutil
import zipfile

import pytest
from fastapi.testclient import TestClient

from corroborate import review, signing, store, transfer
from corroborate.model import Document, Exhibit, Inquiry, new_id
from corroborate.web.app import create_app

PASS = "correct horse"
PEOPLE = ("author", "ann", "ben", "eve")  # eve is on no trust list
PORT = 8765
OWN = f"http://127.0.0.1:{PORT}"
TRUST = 'format = 1\ntitle = "Our site"\nlicence = "CC0-1.0"\n'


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


def test_signing_writes_one_readable_statement(world):
    name = world.sign("author", "submit", world.top)
    statement = signing.read_statement((world.root / name).read_bytes())
    assert len(statement.records) == 4  # top, mid, base and the document
    assert review.statements(world.root, world.top.id)[1] == []


def test_an_author_cannot_approve(world):
    with pytest.raises(store.StoreError, match="submitted this exact content"):
        world.sign("ann", "approve", world.base)
    world.sign("author", "submit", world.base)
    with pytest.raises(store.StoreError, match="cannot approve"):
        world.sign("author", "approve", world.base)


def test_hand_formatted_file_cannot_be_signed(world):
    path = store.record_path(world.root, world.doc.id)
    path.write_bytes(path.read_bytes() + b"# a comment\n")
    with pytest.raises(store.StoreError, match="save it once"):
        world.sign("author", "submit", world.base)


@pytest.mark.parametrize(
    "text",
    ["title = 'T'\nlicence = 'L'\n", TRUST + "extra = 1\n", TRUST + "[[key]]\npublic = 'short'\n"],
)
def test_bad_trust_list_is_refused(tmp_path, text):
    (tmp_path / "trust.toml").write_text(text)
    with pytest.raises(store.StoreError, match="Trust list"):
        review.load_trust(tmp_path / "trust.toml", tmp_path / "collection")


def test_trust_list_inside_the_collection_is_refused(tmp_path):
    (tmp_path / "trust.toml").write_text(TRUST)
    with pytest.raises(store.StoreError, match="inside the collection"):
        review.load_trust(tmp_path / "trust.toml", tmp_path)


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
