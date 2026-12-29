"""One inquiry as readable Markdown. Text from a file must not become a heading, link or tag."""

import re

from . import checks
from .model import Collection, Inquiry, Line, by_title


def _escape_line(line: str) -> str:
    line = line.strip()  # leading spaces would start a code block
    line = re.sub(r"[\\`*_\[\]|~]", r"\\\g<0>", line)
    # "&" only where it could start an entity such as &lt; so ordinary "A & B" stays readable.
    line = re.sub(r"&(?=#|[A-Za-z])", "&amp;", line).replace("<", "&lt;").replace(">", "&gt;")
    # Many viewers link a bare address by itself; these stop it being recognised.
    # For mail addresses only an invisible word joiner works.
    line = line.replace("://", "\\://").replace("@", "@\u2060")
    line = re.sub(r"(?i)\bwww\.", lambda m: m[0][:3] + "\\.", line)
    # Markers that only matter at the start of a line: headings, lists, rules, tables.
    line = re.sub(r"^[#+\-=:]", r"\\\g<0>", line)
    return re.sub(r"^(\d+)([.)])", r"\1\\\2", line)


def _text(text: str, indent: int = 0) -> str:
    first, *rest = [_escape_line(line) for line in text.split("\n")]
    # Later lines are indented to stay inside their list item; blank ones stay blank.
    return "\n".join([first, *(" " * indent + line if line else "" for line in rest)])


def _source(collection: Collection, target: str) -> str:
    """A link to a document, or the title and conclusion of a cited inquiry."""
    if document := collection.documents.get(target):
        name = _text(document.title)
        if document.url:
            # Markdown reads entities inside an address too.
            name = f"[{name}](<{document.url.replace('&', '&amp;')}>)"
        return f"{name}, {_text(document.source_id)}" if document.source_id else name
    if inquiry := collection.inquiries.get(target):
        conclusion = _text(inquiry.conclusion, 2) or "none yet"
        return f"Inquiry “{_text(inquiry.title)}”. Conclusion: {conclusion}"
    return f"{target} (not in this collection)"


def _status(collection: Collection, inquiry_id: str) -> str:
    state = checks.state_of(collection, inquiry_id)
    reasons = [f"**Status:** {state.label}"]
    for heading, ids in (
        ("Rests on withdrawn", state.withdrawn_basis),
        ("Rests on open gaps in", state.hypotheses),
        ("Unfinished", state.unfinished),
    ):
        if ids:
            names = ", ".join(f"“{_text(collection.inquiries[i].title)}”" for i in ids)
            reasons.append(f"{heading}: {names}")
    if state.missing_basis:
        reasons.append(f"Not in this collection: {', '.join(state.missing_basis)}")
    if state.circular:
        reasons.append("Inquiries here cite each other in a circle")
    return ". ".join(reasons) + "."


def _numbered(number: int, line: Line) -> str:
    marker = f"{number}. "
    indent = len(marker)
    answer = "**Open gap.**" if line.is_gap else _text(line.answer, indent)
    if line.exhibits:
        answer += f" (Exhibits: {', '.join(line.exhibits)})"
    return f"{marker}{_text(line.question, indent)}\n\n{' ' * indent}{answer}"


def _exhibits(collection: Collection, inquiry: Inquiry) -> list[str]:
    items = []
    for exhibit in inquiry.exhibits:
        part = f" (part: {_text(exhibit.part, 2)})" if exhibit.part else ""
        items.append(f"- {exhibit.letter}. {_source(collection, exhibit.target)}{part}")
    return items


def _comments(inquiry: Inquiry) -> list[str]:
    numbers = {line.id: f"Line {number}" for number, line in enumerate(inquiry.lines, 1)}
    numbers[""] = "Whole inquiry"
    items = []
    for comment in inquiry.comments:
        about = numbers.get(comment.line, "Deleted line")
        by = f", {_text(comment.by)}" if comment.by else ""
        items.append(f"- {about}{by}: {_text(comment.text, 2)}")
    return items


def _basis(collection: Collection, inquiry_id: str) -> list[str]:
    """Everything cited at any depth: inquiries with their label, then documents."""
    documents, inquiries = checks.rests_on(collection, inquiry_id)
    items = [
        f"- Inquiry “{_text(i.title)}” ({checks.state_of(collection, i.id).label})"
        for i in by_title(collection.inquiries[i] for i in inquiries - {inquiry_id})
    ]
    for document in by_title(collection.documents[i] for i in documents):
        items.append(f"- {_source(collection, document.id)}")
    return items


def to_markdown(collection: Collection, inquiry_id: str) -> str:
    """KeyError if the collection has no such inquiry."""
    inquiry = collection.inquiries[inquiry_id]
    label = checks.state_of(collection, inquiry_id).label
    parts = [f"# {_text(inquiry.title)}", _status(collection, inquiry_id)]

    def section(heading: str, items: list[str], between: str = "\n") -> None:
        if items:
            parts.extend([f"## {heading}", between.join(items)])

    if inquiry.note:
        parts.append(_text(inquiry.note))
    if inquiry.when:
        parts.append(f"**When:** {inquiry.when.text}")
    if inquiry.where:
        parts.append(f"**Where:** {_text(inquiry.where)}")
    section("Exhibits", _exhibits(collection, inquiry))
    lines = [_numbered(number, line) for number, line in enumerate(inquiry.lines, 1)]
    section("Questions and answers", lines, "\n\n")
    if inquiry.conclusion:
        heading = "Conclusion" if label == "complete" else f"Conclusion ({label})"
        section(heading, [_text(inquiry.conclusion)])
    problems = checks.problems(collection, inquiry_id)
    section("Problems", [f"- {_text(problem.message, 2)}" for problem in problems])
    section("Review comments", _comments(inquiry))
    section("Rests on", _basis(collection, inquiry_id))
    return "\n\n".join(parts) + "\n"
