"""Installing an offered commit beside the running copy. uv is not run."""

# ruff: noqa: F811 (the imported fixture is named again as an argument)

import pytest
from test_update import COMMIT, archive, github  # noqa: F401

from corroborate import installer, update

LAUNCHER = "0.1.0 abc"
SHORT = COMMIT[:12]


def source(*, updater=True) -> bytes:
    names = ["uv.lock"]
    if updater:
        names += [f"corroborate/{name}" for name in installer.UPDATER]
    return archive(*(f"Corroborate-x/client/{name}" for name in names))


@pytest.fixture
def built(monkeypatch):
    """Stands in for uv: makes the folder and records the version asked for."""
    versions = []

    def build(uv, project, environment, version, commit):
        environment.mkdir()
        versions.append(version)

    monkeypatch.setattr(installer, "build", build)
    monkeypatch.setattr(installer, "_version", lambda project: "0.0.1")
    return versions


def release(version="99.0.0"):
    return update.Offer(COMMIT, version, "")


ALPHA = update.Offer(COMMIT, None, "")


def install(app, offer, collection=None):
    return installer.install(app, "uv", offer, LAUNCHER, collection)


def test_a_release_becomes_current(github, built, tmp_path):
    github.zip = source()
    app = tmp_path / "app"
    for name in ("0.0.1-" + "0" * 12, "download-left", "keep-me"):
        (app / name).mkdir(parents=True)
    assert install(app, release(), collection=tmp_path) is None  # no copy for a release
    folder = f"99.0.0-{SHORT}"
    state = update.read_current(app)
    assert state["current"] == {"version": "99.0.0", "folder": folder}
    assert state["launcher"] == LAUNCHER
    assert github.asked == [f"/{update.REPO}/zip/{COMMIT}"]
    assert sorted(p.name for p in app.iterdir() if p.is_dir()) == [folder, "keep-me"]


def test_an_alpha_copies_the_collection_first(github, built, tmp_path):
    github.zip = source()
    collection = tmp_path / "collection"
    (collection / "documents").mkdir(parents=True)
    (collection / "documents" / "a.toml").write_text("mine", encoding="utf-8")
    copy = install(tmp_path / "app", ALPHA, collection)
    assert (copy / "documents" / "a.toml").read_text(encoding="utf-8") == "mine"
    assert copy.parent == tmp_path and copy != collection
    current = update.read_current(tmp_path / "app")["current"]
    assert current == {"version": "0.0.1", "folder": f"0.0.1-{SHORT}-alpha", "backup": str(copy)}


def test_no_copy_no_alpha(github, built, tmp_path, monkeypatch):
    github.zip = source()
    with pytest.raises(update.Failed, match="nothing was installed"):
        install(tmp_path / "app", ALPHA, tmp_path / "not-there")
    assert [p.name for p in (tmp_path / "app").iterdir()] == ["update.lock"]


def test_an_earlier_copy_is_not_overwritten(tmp_path):
    collection = tmp_path / "collection"
    collection.mkdir()
    first = installer.back_up(collection)
    (first / "kept").touch()
    try:
        installer.back_up(collection)  # in the same second: refused
    except update.Failed:
        pass
    assert (first / "kept").exists()


@pytest.mark.parametrize("offer", [ALPHA, release()])
def test_a_commit_without_the_updater_is_refused(github, built, tmp_path, offer):
    github.zip = source(updater=False)
    with pytest.raises(update.Failed, match="no updater"):
        install(tmp_path, offer)
    assert built == []


def test_a_failed_install_changes_nothing(github, tmp_path, monkeypatch):
    def fail(uv, project, environment, version, commit):
        environment.mkdir()
        raise update.Failed("no")

    github.zip = source()
    monkeypatch.setattr(installer, "build", fail)
    with pytest.raises(update.Failed, match="^no$"):
        install(tmp_path, release())
    assert [p.name for p in tmp_path.iterdir()] == ["update.lock"]


@pytest.mark.parametrize("flags, method", [(1, 0), (0, 99)])  # encrypted, unknown compression
def test_a_zip_that_cannot_be_read_is_refused(tmp_path, flags, method):
    data = bytearray(archive("top/client/uv.lock"))
    for start in (data.index(b"PK\x03\x04") + 6, data.index(b"PK\x01\x02") + 8):
        data[start], data[start + 2] = flags, method
    (tmp_path / "a.zip").write_bytes(data)
    with pytest.raises(update.Failed, match="can be read"):
        installer.unpack(tmp_path / "a.zip", tmp_path / "out")


def test_a_failed_write_of_current_json_leaves_nothing(tmp_path):
    (tmp_path / "current.json").mkdir()  # cannot be replaced by a file
    with pytest.raises(OSError):
        update.write_current(tmp_path, None, None, LAUNCHER)
    assert [p.name for p in tmp_path.iterdir()] == ["current.json"]


def test_no_downgrade(tmp_path):
    with pytest.raises(update.Failed, match="older than this copy"):
        install(tmp_path, release("0.0.1"))


@pytest.mark.parametrize("name", ["../out", "a/../../out", "/out", "a\\..\\out", "C:/out"])
def test_a_zip_cannot_write_outside(tmp_path, name):
    (tmp_path / "a.zip").write_bytes(archive(name))
    with pytest.raises(update.Failed, match="not allowed"):
        installer.unpack(tmp_path / "a.zip", tmp_path / "out" / "source")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.zip"]
