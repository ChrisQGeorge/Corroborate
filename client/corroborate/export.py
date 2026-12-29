"""One inquiry as readable Markdown. Text from a file must not become a heading, link or tag."""

import re

from . import checks
from .model import Collection, Line


def _escape_line(line: str) -> str:
    line = line.strip()  # leading spaces would start a code block
    line = re.sub(r"[\\`*_\[\]|~]", r"\\\g<0>", line)
    line = re.sub(r"&(?=#|[A-Za-z])", "&amp;", line).replace("<", "&lt;").replace(">", "&gt;")
    # Many viewers link a bare address by itself; these stop it being recognised.
    # For mail addresses only an invisible word joiner works.
    line = line.replace("://", "\\://").replace("@", "@\u2060")
    line = re.sub(r"(?i)\bwww\.", lambda m: m[0][:3] + "\\.", line)
    # Markers that only matter at the start of a line: headings, lists, rules, tables.
    line = re.sub(r"^[#+\-=:]", r"\\\g<0>", line)
    return re.sub(r"^(\d+)([.)])", r"\1\\\2", line)


def _text(text: str, indent: int = 0) -> str:
    lines = [_escape_line(line) for line in text.split("\n")]
    return ("\n" + " " * indent).join(lines).replace(" " * indent + "\n", "\n")


def _source(collection: Collection, target: str) -> str:
    """A link to a document, or the title and conclusion of a cited inquiry."""
    if document := collection.documents.get(target):
        name = _text(document.title)
        if document.url:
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
    ):
        if ids:
            names = ", ".join(f"“{_text(collection.inquiries[i].title)}”" for i in ids)
            reasons.append(f"{heading}: {names}")
    if state.missing_basis:
        reasons.append(f"Not in this collection: {', '.join(state.missing_basis)}")
    return ". ".join(reasons) + "."


def _numbered(number: int, line: Line) -> str:
    marker = f"{number}. "
    indent = len(marker)
    answer = "**Open gap.**" if line.is_gap else _text(line.answer, indent)
    if line.exhibits:
        answer += f" (Exhibits: {', '.join(line.exhibits)})"
    return f"{marker}{_text(line.question, indent)}\n\n{' ' * indent}{answer}"


def to_markdown(collection: Collection, inquiry_id: str) -> str:
    """KeyError if the collection has no such inquiry."""
    inquiry = collection.inquiries[inquiry_id]
    parts = [f"# {_text(inquiry.title)}", _status(collection, inquiry_id)]

    def section(heading: str, items: list[str], between: str = "\n") -> None:
        if items:
            parts.extend([f"## {heading}", between.join(items)])

    if inquiry.note:
        parts.append(_text(inquiry.note))
    if when := inquiry.when:
        parts.append(f"**When:** {when.start}" + (f" to {when.end}" if when.end else ""))
    if inquiry.where:
        parts.append(f"**Where:** {_text(inquiry.where)}")

    exhibits = []
    for exhibit in inquiry.exhibits:
        part = f", {_text(exhibit.part, 2)}" if exhibit.part else ""
        exhibits.append(f"- {exhibit.letter}. {_source(collection, exhibit.target)}{part}")
    section("Exhibits", exhibits)
    lines = [_numbered(number, line) for number, line in enumerate(inquiry.lines, 1)]
    section("Questions and answers", lines, "\n\n")
    if inquiry.conclusion:
        section("Conclusion", [_text(inquiry.conclusion)])
    problems = checks.problems(collection, inquiry_id)
    section("Problems", [f"- {_text(problem.message, 2)}" for problem in problems])

    numbers = {line.id: f"Line {number}" for number, line in enumerate(inquiry.lines, 1)}
    numbers[""] = "Whole inquiry"
    comments = []
    for comment in inquiry.comments:
        about = numbers.get(comment.line, "Deleted line")
        by = f", {_text(comment.by)}" if comment.by else ""
        comments.append(f"- {about}{by}: {_text(comment.text, 2)}")
    section("Review comments", comments)

    documents, inquiries = checks.cited(collection, inquiry_id)
    others = sorted(inquiries - {inquiry_id}, key=lambda i: (collection.inquiries[i].title, i))
    basis = [
        f"- Inquiry “{_text(collection.inquiries[i].title)}” "
        f"({checks.state_of(collection, i).label})"
        for i in others
    ]
    for i in sorted(documents, key=lambda i: (collection.documents[i].title, i)):
        basis.append(f"- {_source(collection, i)}")
    section("Rests on", basis)
    return "\n\n".join(parts) + "\n"
