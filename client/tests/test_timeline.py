from corroborate.model import Collection, Exhibit, Inquiry, Line, When
from corroborate.timeline import entries


def inquiry(n, start="", cites=0, gap=False, **fields):
    exhibits = [Exhibit(letter="A", target=f"inq-{cites:016x}")] if cites else []
    return Inquiry(
        id=f"inq-{n:016x}",
        title=f"Inquiry {n}",
        when=When(start=start) if start else None,
        exhibits=exhibits,
        lines=[Line(id="ln-00000001", question="Q?", answer="" if gap else "Yes")],
        conclusion="So.",
        **fields,
    )


def test_dated_inquiries_in_order_with_their_state():
    records = [
        inquiry(1, "2007-03", where="Lisbon"),
        inquiry(2, "2006-12-21", gap=True),
        inquiry(3, "2006", cites=2),
        inquiry(4, "2008", withdrawn=True),
        inquiry(5, "2009", cites=4),
        inquiry(6),  # undated, so not on the timeline
    ]
    found = entries(Collection(inquiries={i.id: i for i in records}))
    assert [(e.title, e.label) for e in found] == [
        ("Inquiry 3", "rests on hypothesis"),
        ("Inquiry 2", "hypothesis"),
        ("Inquiry 1", "complete"),
        ("Inquiry 4", "withdrawn"),
        ("Inquiry 5", "basis withdrawn"),
    ]
    assert found[2].where == "Lisbon"


def test_empty_collection():
    assert entries(Collection()) == []
