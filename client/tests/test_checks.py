from corroborate.checks import cited, cited_by, find_cycle, problems, state_of
from corroborate.model import Collection, Comment, Document, Exhibit, Inquiry, Line

DOC = f"doc-{1:016x}"


def iid(n):
    return f"inq-{n:016x}"


def inquiry(n, *targets, gap=False, **fields):
    """A sound inquiry: one answered line that uses every exhibit."""
    exhibits = [Exhibit(letter=chr(65 + i), target=t) for i, t in enumerate(targets)]
    line = Line(
        id="ln-00000001",
        question="Q?",
        answer="" if gap else "Yes",
        exhibits=[e.letter for e in exhibits],
    )
    fields = {"title": f"Inquiry {n}", "conclusion": "So.", "lines": [line]} | fields
    return Inquiry(id=iid(n), exhibits=exhibits, **fields)


def collection(*inquiries):
    return Collection(
        documents={DOC: Document(id=DOC, title="A document")},
        inquiries={i.id: i for i in inquiries},
    )


def codes(found, n):
    return [p.code for p in problems(found, iid(n))]


def test_gap_propagates_two_levels_and_clears():
    found = collection(inquiry(1, DOC, gap=True), inquiry(2, iid(1)), inquiry(3, iid(2)))
    assert state_of(found, iid(1)).label == "hypothesis"
    for n in (2, 3):
        assert state_of(found, iid(n)).label == "rests on hypothesis"
        assert state_of(found, iid(n)).hypotheses == [iid(1)]

    found.inquiries[iid(1)] = inquiry(1, DOC)
    assert [state_of(found, iid(n)).label for n in (1, 2, 3)] == ["complete"] * 3


def test_withdrawal_flags_every_level_and_deletes_nothing():
    found = collection(inquiry(1, withdrawn=True), inquiry(2, iid(1)), inquiry(3, iid(2)))
    assert state_of(found, iid(1)).label == "withdrawn"
    for n in (2, 3):
        assert state_of(found, iid(n)).label == "basis withdrawn"
        assert state_of(found, iid(n)).withdrawn_basis == [iid(1)]
    assert len(found.inquiries) == 3


def test_missing_citations_are_reported_at_any_depth():
    gone_doc = f"doc-{9:016x}"
    found = collection(inquiry(1, gone_doc, iid(9)), inquiry(2, iid(1)))
    assert codes(found, 1) == ["missing-target", "missing-target"]
    assert codes(found, 2) == []
    assert state_of(found, iid(2)).missing_basis == [gone_doc, iid(9)]
    assert state_of(found, iid(2)).label == "basis missing"


def test_cited_and_cited_by():
    found = collection(inquiry(1, DOC), inquiry(2, iid(1)), inquiry(3, iid(2), iid(9)))
    assert cited(found, iid(3)) == ({DOC}, {iid(1), iid(2), iid(3)})
    assert cited_by(found, iid(1)) == [iid(2)]
    assert cited_by(found, DOC) == [iid(1)]


def test_form_problems():
    lines = [
        Line(id="ln-00000001", question="Q?", answer="Yes", exhibits=["B", "B"]),
        Line(id="ln-00000002", question="Open?"),
    ]
    comments = [Comment(id="cm-00000001", line="ln-0000000f", text="Why?")]
    draft = inquiry(2, iid(1), lines=lines, comments=comments, conclusion="")
    found = collection(inquiry(1, conclusion=""), draft)
    assert codes(found, 2) == [
        "undefined-exhibit",
        "unused-exhibit",
        "cited-has-no-conclusion",
        "no-conclusion",
        "orphan-comment",
    ]
    undefined = problems(found, iid(2))[0]
    assert (undefined.line, undefined.letter) == ("ln-00000001", "B")


def test_cycle_of_one_and_of_three():
    alone = collection(inquiry(1, iid(1)))
    assert find_cycle(alone.inquiries) == [iid(1)]
    assert codes(alone, 1) == ["cycle"]

    # 4 leads into the ring but is not part of it.
    ring = collection(
        inquiry(4, iid(1)), inquiry(1, iid(2)), inquiry(2, iid(3)), inquiry(3, iid(1))
    )
    assert find_cycle(ring.inquiries) == [iid(1), iid(2), iid(3)]
    assert "cycle" in codes(ring, 1)
    assert "cycle" not in codes(ring, 4)


def test_hand_made_cycle_does_not_hang():
    found = collection(inquiry(1, iid(2), gap=True), inquiry(2, iid(1)))
    assert state_of(found, iid(1)).hypotheses == []  # its own gap is not its basis
    assert state_of(found, iid(2)).hypotheses == [iid(1)]
    assert cited(found, iid(1)) == (set(), {iid(1), iid(2)})


def test_shared_basis_is_not_a_cycle():
    found = collection(inquiry(1), inquiry(2, iid(1)), inquiry(3, iid(1), iid(2)))
    assert find_cycle(found.inquiries) == []


def test_long_chain():
    chain = [inquiry(1, gap=True)] + [inquiry(n, iid(n - 1)) for n in range(2, 2001)]
    found = collection(*reversed(chain))
    assert find_cycle(found.inquiries) == []
    assert state_of(found, iid(2000)).hypotheses == [iid(1)]
    assert codes(found, 2000) == []
