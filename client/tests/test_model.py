import re

import pytest
from pydantic import ValidationError

from corroborate import model
from corroborate.model import Document, Exhibit, Inquiry, Line, State, When

DOC = "doc-0123456789abcdef"
INQ = "inq-0123456789abcdef"


def test_new_ids_match_their_patterns():
    for kind, pattern in [
        ("doc", model.DOCUMENT_ID),
        ("inq", model.INQUIRY_ID),
        ("ln", model.LINE_ID),
        ("cm", model.COMMENT_ID),
    ]:
        assert re.fullmatch(pattern, model.new_id(kind))


@pytest.mark.parametrize("bad", ["../x", "doc-XYZ", DOC + "\n", "inq-0123456789abcdef"])
def test_document_id_is_strict(bad):
    with pytest.raises(ValidationError):
        Document(id=bad, title="t")


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///x", "http://a b"])
def test_only_web_links(url):
    with pytest.raises(ValidationError):
        Document(id=DOC, title="t", url=url)


def test_file_hash_and_its_date():
    digest = "0123456789abcdef" * 4
    doc = Document(id=DOC, title="t", sha256=digest.upper(), sha256_date="2026-01-31")
    assert doc.sha256 == digest
    assert Document(id=DOC, title="t", sha256=digest).sha256_date == ""
    for bad in [
        {"sha256": digest[:-1]},
        {"sha256": "g" * 64},
        {"sha256_date": "2026-01-31"},
        {"sha256": digest, "sha256_date": "2026-01"},
    ]:
        with pytest.raises(ValidationError):
            Document(id=DOC, title="t", **bad)


def test_partial_dates():
    for good in ["2006", "2006-12", "2006-12-21"]:
        assert When(start=good).start == good
    for bad in ["", "06", "2006-13", "2006-02-30", "2006-1-1", "20061221"]:
        with pytest.raises(ValidationError):
            When(start=bad)
    assert When(start="2006-12-21", end="2006").end == "2006"
    with pytest.raises(ValidationError):
        When(start="2006-12", end="2006-11-30")


def test_blank_answer_is_a_gap_and_crlf_is_normalised():
    assert Line(id="ln-00000000", question="Why?", answer="  ").is_gap
    assert Line(id="ln-00000000", question="a\r\nb").question == "a\nb"


def test_unknown_keys_and_duplicate_letters_are_refused():
    with pytest.raises(ValidationError):
        Document(id=DOC, title="t", tittle="typo")
    exhibit = Exhibit(letter="A", target=DOC)
    with pytest.raises(ValidationError):
        Inquiry(id=INQ, title="t", exhibits=[exhibit, exhibit])


def test_next_letter_skips_letters_still_referred_to():
    inquiry = Inquiry(
        id=INQ,
        title="t",
        exhibits=[Exhibit(letter="A", target=DOC)],
        lines=[Line(id="ln-00000000", question="q", exhibits=["B"])],
    )
    assert model.next_letter(inquiry) == "C"


def test_state_label_takes_the_most_serious():
    assert State().label == "complete"
    assert State(hypotheses=[INQ]).label == "rests on hypothesis"
    assert State(gaps=["ln-00000000"], hypotheses=[INQ]).label == "hypothesis"
    assert State(gaps=["ln-00000000"], withdrawn_basis=[INQ]).label == "basis withdrawn"
    assert State(withdrawn=True, withdrawn_basis=[INQ]).label == "withdrawn"
