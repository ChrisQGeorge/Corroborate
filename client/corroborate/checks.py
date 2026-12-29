"""What follows from how inquiries cite each other, and the faults of form.

Pure functions over the models. Files edited by hand can hold a citation cycle, so
every walk remembers where it has been, and none recurses (chains can be long).
"""

from collections.abc import Mapping

from .model import Collection, Inquiry, Problem, State


def _targets(inquiry: Inquiry) -> list[str]:
    return [exhibit.target for exhibit in inquiry.exhibits]


def _reachable(collection: Collection, inquiry_id: str) -> set[str]:
    """The inquiry and every id it cites at any depth, whether or not the collection has it."""
    seen = {inquiry_id}
    todo = [inquiry_id]
    while todo:
        inquiry = collection.inquiries.get(todo.pop())
        for target in _targets(inquiry) if inquiry else []:
            if target not in seen:
                seen.add(target)
                todo.append(target)
    return seen


def find_cycle(inquiries: Mapping[str, Inquiry]) -> list[str]:
    """The ids in one citation cycle, or [] if there is none."""
    finished: set[str] = set()
    for start in inquiries:
        if start in finished:
            continue
        # The chain being followed, in order: id -> the targets not yet visited.
        path = {start: iter(_targets(inquiries[start]))}
        while path:
            current = next(reversed(path))
            target = next(path[current], None)
            if target is None:
                del path[current]
                finished.add(current)
            elif target in path:
                chain = list(path)
                return chain[chain.index(target) :]
            elif target in inquiries and target not in finished:
                path[target] = iter(_targets(inquiries[target]))
    return []


def cited(collection: Collection, inquiry_id: str) -> tuple[set[str], set[str]]:
    """(document ids, inquiry ids) cited at any depth that exist, the inquiry itself included."""
    reach = _reachable(collection, inquiry_id)
    return reach & collection.documents.keys(), reach & collection.inquiries.keys()


def cited_by(collection: Collection, target_id: str) -> list[str]:
    """Ids of the inquiries that cite this record directly, ordered by their titles."""
    citing = [i for i in collection.inquiries.values() if target_id in _targets(i)]
    return [i.id for i in sorted(citing, key=lambda i: (i.title, i.id))]


def state_of(collection: Collection, inquiry_id: str) -> State:
    """KeyError if the collection has no such inquiry."""
    inquiry = collection.inquiries[inquiry_id]
    reach = _reachable(collection, inquiry_id)
    others = sorted(reach - {inquiry_id})
    basis = [collection.inquiries[i] for i in others if i in collection.inquiries]
    return State(
        withdrawn=inquiry.withdrawn,
        gaps=[line.id for line in inquiry.lines if line.is_gap],
        hypotheses=[i.id for i in basis if any(line.is_gap for line in i.lines)],
        withdrawn_basis=[i.id for i in basis if i.withdrawn],
        missing_basis=sorted(reach - collection.documents.keys() - collection.inquiries.keys()),
    )


def problems(collection: Collection, inquiry_id: str) -> list[Problem]:
    """Faults of form in one inquiry. KeyError if the collection has no such inquiry."""
    inquiry = collection.inquiries[inquiry_id]
    letters = {exhibit.letter for exhibit in inquiry.exhibits}
    found: list[Problem] = []

    def add(code: str, message: str, **where: str) -> None:
        found.append(Problem(code=code, message=message, **where))

    for number, line in enumerate(inquiry.lines, 1):
        for letter in dict.fromkeys(line.exhibits):  # once each, in order
            if letter not in letters:
                message = f"Line {number} uses exhibit {letter}, which does not exist."
                add("undefined-exhibit", message, line=line.id, letter=letter)

    used = {letter for line in inquiry.lines for letter in line.exhibits}
    for exhibit in inquiry.exhibits:
        name, target = exhibit.letter, exhibit.target
        if name not in used:
            add("unused-exhibit", f"Exhibit {name} is not used by any line.", letter=name)
        if target not in collection.documents and target not in collection.inquiries:
            message = f"Exhibit {name} cites {target}, which is not in this collection."
            add("missing-target", message, letter=name)
        cited_inquiry = collection.inquiries.get(target)
        if cited_inquiry and not cited_inquiry.conclusion:
            message = f"Exhibit {name} cites “{cited_inquiry.title}”, which has no conclusion."
            add("cited-has-no-conclusion", message, letter=name)

    if not inquiry.conclusion:
        add("no-conclusion", "There is no conclusion yet.")

    line_ids = {line.id for line in inquiry.lines}
    for comment in inquiry.comments:
        if comment.line and comment.line not in line_ids:
            add("orphan-comment", "A comment refers to a line that no longer exists.")

    if any(inquiry_id in _reachable(collection, target) for target in _targets(inquiry)):
        add("cycle", "This inquiry cites itself, directly or through other inquiries.")
    return found
