import pytest

from corroborate.model import Document, new_id, printable


@pytest.mark.parametrize("bad", ["\u202e", "\u2066"])
def test_direction_overrides_are_refused(bad):
    with pytest.raises(ValueError):
        Document(id=new_id("doc"), title=f"a{bad}b")


def test_url_cannot_hide_the_host_behind_a_name():
    with pytest.raises(ValueError):
        Document(id=new_id("doc"), title="t", url="https://real.example@other.example/x")
    Document(id=new_id("doc"), title="t", url="https://example.org/@name?to=a@b")


def test_terminal_control_codes_are_shown_not_run():
    assert printable("a\x1b[2K\rb\nc") == "a\\x1b[2K\\rb\nc"
