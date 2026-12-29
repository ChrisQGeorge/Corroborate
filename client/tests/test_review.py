import pytest

from corroborate import review, store

TRUST = 'format = 1\ntitle = "Our site"\nlicence = "CC0-1.0"\n'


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
