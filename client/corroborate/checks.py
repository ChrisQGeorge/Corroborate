"""What follows from how inquiries cite each other, and the faults of form.

Pure functions over the models. Files edited by hand can hold a citation circle, so
every walk remembers where it has been, and none recurses (chains can be long).
"""

from collections.abc import Mapping
from graphlib import CycleError, TopologicalSorter

from .model import Collection, Inquiry, Problem, State, by_title


def _targets(inquiry: Inquiry) -> list[str]:
    return [exhibit.target for exhibit in inquiry.exhibits]


def _reachable(inquiries: Mapping[str, Inquiry], start: str) -> set[str]:
    """start and every id cited from it at any depth, whether or not there is such a record."""
    seen = {start}
    todo = [start]
    while todo:
        inquiry = inquiries.get(todo.pop())
        for target in _targets(inquiry) if inquiry else []:
            if target not in seen:
                seen.add(target)
                todo.append(target)
    return seen


def new_circle(
    before: Mapping[str, Inquiry], after: Mapping[str, Inquiry]
) -> tuple[str, str] | None:
    """(citing id, cited id) for a citation added in `after` that closes a circle, or None.

    Only added citations count, so a circle somebody typed by hand does not block other saves.
    """
    for inquiry_id, inquiry in after.items():
        old = set(_targets(before[inquiry_id])) if inquiry_id in before else set()
        for target in _targets(inquiry):
            if target not in old and inquiry_id in _reachable(after, target):
                return inquiry_id, target
    return None


def _has_circle(inquiries: list[Inquiry]) -> bool:
    try:
        TopologicalSorter({i.id: _targets(i) for i in inquiries}).prepare()
    except CycleError:
        return True
    return False


def rests_on(collection: Collection, inquiry_id: str) -> tuple[set[str], set[str]]:
    """(document ids, inquiry ids) cited at any depth that exist, the inquiry itself included."""
    reach = _reachable(collection.inquiries, inquiry_id)
    return reach & collection.documents.keys(), reach & collection.inquiries.keys()


def cited_by(collection: Collection, target_id: str) -> list[str]:
    """Ids of the inquiries that cite this record directly, ordered by their titles."""
    return [i.id for i in by_title(collection.inquiries.values()) if target_id in _targets(i)]


def _missing_letters(inquiry: Inquiry) -> list[tuple[int, str]]:
    """(line number, letter) for each use of an exhibit that does not exist."""
    letters = {exhibit.letter for exhibit in inquiry.exhibits}
    return [
        (number, letter)
        for number, line in enumerate(inquiry.lines, 1)
        for letter in dict.fromkeys(line.exhibits)  # once each, in order
        if letter not in letters
    ]


def state_of(collection: Collection, inquiry_id: str) -> State:
    """KeyError if the collection has no such inquiry."""
    inquiry = collection.inquiries[inquiry_id]
    reach = _reachable(collection.inquiries, inquiry_id)
    under = [collection.inquiries[i] for i in sorted(reach) if i in collection.inquiries]
    basis = [i for i in under if i.id != inquiry_id]
    return State(
        withdrawn=inquiry.withdrawn,
        gaps=[line.id for line in inquiry.lines if line.is_gap],
        hypotheses=[i.id for i in basis if any(line.is_gap for line in i.lines)],
        withdrawn_basis=[i.id for i in basis if i.withdrawn],
        missing_basis=sorted(reach - collection.records.keys()),
        circular=_has_circle(under),
        unfinished=[i.id for i in under if not i.conclusion or _missing_letters(i)],
    )


def _exhibit_problems(collection: Collection, inquiry: Inquiry) -> list[Problem]:
    used = {letter for line in inquiry.lines for letter in line.exhibits}
    found = []

    def add(code: str, message: str) -> None:
        found.append(Problem(code=code, message=message))

    for exhibit in inquiry.exhibits:
        name, target = exhibit.letter, exhibit.target
        if name not in used:
            add("unused-exhibit", f"Exhibit {name} is not used by any line.")
        if target not in collection.records:
            message = f"Exhibit {name} cites {target}, which is not in this collection."
            add("missing-target", message)
        cited = collection.inquiries.get(target)
        if cited and not cited.conclusion:
            message = f"Exhibit {name} cites “{cited.title}”, which has no conclusion."
            add("cited-has-no-conclusion", message)
    return found


def problems(collection: Collection, inquiry_id: str) -> list[Problem]:
    """Faults of form in one inquiry. KeyError if the collection has no such inquiry."""
    inquiry = collection.inquiries[inquiry_id]
    found = [
        Problem(
            code="undefined-exhibit",
            message=f"Line {number} uses exhibit {letter}, which does not exist.",
        )
        for number, letter in _missing_letters(inquiry)
    ]
    found += _exhibit_problems(collection, inquiry)
    if not inquiry.conclusion:
        found.append(Problem(code="no-conclusion", message="There is no conclusion yet."))
    line_ids = {line.id for line in inquiry.lines}
    for comment in inquiry.comments:
        if comment.line and comment.line not in line_ids:
            message = "A comment refers to a line that no longer exists."
            found.append(Problem(code="orphan-comment", message=message))
    if any(inquiry_id in _reachable(collection.inquiries, t) for t in _targets(inquiry)):
        message = "This inquiry cites itself, directly or through other inquiries."
        found.append(Problem(code="cycle", message=message))
    return found
