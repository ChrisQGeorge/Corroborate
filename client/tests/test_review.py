import shutil

import pytest

from corroborate import review, signing, store
from corroborate.model import Document, Exhibit, Inquiry, new_id

PASS = "correct horse"
PEOPLE = ("author", "ann", "ben", "eve")  # eve is on no trust list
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
