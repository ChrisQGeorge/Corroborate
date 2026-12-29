import re

import pytest

from corroborate.export import to_markdown
from corroborate.model import Collection, Comment, Document, Exhibit, Inquiry, Line, When

DOC = "doc-0123456789abcdef"
ONE = "inq-1111111111111111"
TWO = "inq-2222222222222222"


def collection(*inquiries, **document) -> Collection:
    document = Document(id=DOC, **{"title": "House photo", **document})
    return Collection(documents={DOC: document}, inquiries={i.id: i for i in inquiries})


def test_shape_of_an_export():
    first = Inquiry(
        id=ONE,
        title="When was it taken?",
        conclusion="December.",
        exhibits=[Exhibit(letter="A", target=DOC, part="page 2")],
        lines=[
            Line(id="ln-00000001", question="What do you see?", answer="A pool.", exhibits=["A"]),
            Line(id="ln-00000002", question="Which day?"),
        ],
        comments=[Comment(id="cm-00000001", line="ln-00000002", by="R", text="Check the log.")],
    )
    second = Inquiry(
        id=TWO,
        title="Where is it?",
        when=When(start="2006-12-21", end="2006-12-23"),
        where="Sao Paulo",
        exhibits=[Exhibit(letter="A", target=ONE)],
    )
    both = collection(first, second, url="https://example.org/a_(1)?x=1&y=2", source_id="EX-1")
    link = "[House photo](<https://example.org/a_(1)?x=1&amp;y=2>), EX-1"

    text = to_markdown(both, ONE)
    assert text.startswith("# When was it taken?\n\n**Status:** hypothesis.\n")
    assert f"- A. {link} (part: page 2)" in text
    assert "1. What do you see?\n\n   A pool. (Exhibits: A)" in text
    assert "2. Which day?\n\n   **Open gap.**" in text
    assert "## Conclusion (hypothesis)\n\nDecember." in text
    assert "- Line 2, R: Check the log." in text
    assert f"## Rests on\n\n- {link}" in text

    text = to_markdown(both, TWO)
    assert "rests on hypothesis. Rests on open gaps in: “When was it taken?”." in text
    assert "**When:** 2006-12-21 to 2006-12-23\n\n**Where:** Sao Paulo" in text
    assert "- A. Inquiry “When was it taken?”. Conclusion: December." in text
    assert "- Inquiry “When was it taken?” (hypothesis)" in text
    assert "## Problems" in text and "no conclusion" in text

    with pytest.raises(KeyError):
        to_markdown(both, "inq-9999999999999999")


HOSTILE = (
    "<script>alert(1)</script> [click](javascript:alert(1)) ![x](http://e.test/x.png)\n"
    "# heading\n===\n---\n+ item\n1. item\n> quote\n```\n    indented\n"
    "| a |\n:-\n<http://e.test> www.e.test a@e.test &lt; &#60; [r]: http://e.test"
)


def test_hostile_text_is_inert():
    one_line = HOSTILE.replace("\n", " ")
    inquiry = Inquiry(
        id=ONE,
        title=one_line,
        note=HOSTILE,
        conclusion=HOSTILE,
        where=one_line,
        exhibits=[Exhibit(letter="A", target=DOC, part=HOSTILE)],
        lines=[Line(id="ln-00000001", question=HOSTILE, answer=HOSTILE)],
        comments=[Comment(id="cm-00000001", by=one_line, text=HOSTILE)],
    )
    text = to_markdown(collection(inquiry, title=one_line, source_id=one_line), ONE)
    assert "<" not in text and ">" not in text
    assert not re.search(r"(?<!\\)[\[\]`|]", text)  # no link, code or table syntax
    assert not re.search(r"(?i)(?<!\\)://|@(?!\u2060)|www\.", text)
    headings = re.findall(r"^\s*#.*", text, re.MULTILINE)
    assert [h.split()[1] for h in headings[1:]] == [
        "Exhibits", "Questions", "Conclusion", "Problems", "Review", "Rests",
    ]  # fmt: skip
    assert not re.search(r"^\s*(===|---|\+ |> )", text, re.MULTILINE)
