"""DOJ file numbers (EFTA and 8 digits): their data set and link. Nothing here uses the network."""

import re
from typing import NamedTuple

HOST = "www.justice.gov"
CHECKED_ON = "2026-12-29"


class DataSet(NamedTuple):
    first: int
    last: int
    # A number whose file was seen on justice.gov, or None. One file shows only that this
    # number is in this set; it does not show where the set begins or ends.
    seen: int | None


# The first and last numbers are unconfirmed figures, except where "seen" is the first one.
SETS = {
    1: DataSet(1, 3158, 333),
    2: DataSet(3159, 3857, 3159),
    3: DataSet(3858, 5586, 3858),
    4: DataSet(5705, 8320, 5705),
    5: DataSet(8409, 8528, 8409),
    6: DataSet(8529, 8998, 8529),
    7: DataSet(9016, 9664, 9016),
    8: DataSet(9676, 39023, 9676),
    9: DataSet(39025, 1262781, 254398),
    10: DataSet(1262782, 2205654, 1262782),
    11: DataSet(2205655, 2730264, None),  # 2205655 was asked for and not found
    12: DataSet(2730265, 2858497, 2730265),
}


def number_of(source_id: str) -> int | None:
    """The file number, only if the whole source ID is one."""
    match = re.fullmatch(r"[Ee][Ff][Tt][Aa]([0-9]{8})", source_id)
    return int(match[1]) if match else None


def set_of(number: int) -> int | None:
    return next((n for n, s in SETS.items() if s.first <= number <= s.last), None)


def path_of(number: int) -> str | None:
    """The path on HOST, built from the number alone."""
    data_set = set_of(number)
    return f"/epstein/files/DataSet%20{data_set}/EFTA{number:08d}.pdf" if data_set else None


def link(source_id: str) -> str:
    """The address of the file, or "" if there is none to offer."""
    number = number_of(source_id)
    path = None if number is None else path_of(number)
    return f"https://{HOST}{path}" if path else ""


def note(source_id: str) -> str:
    """What to tell the user about this source ID. "" if it is not a DOJ file number."""
    number = number_of(source_id)
    if number is None:
        return ""
    data_set = set_of(number)
    if data_set is None:
        return (
            "No link: this number is outside the known ranges of the 12 DOJ data sets, "
            "or in a gap between two of them."
        )
    seen = SETS[data_set].seen
    if seen == number:
        return f"DOJ data set {data_set}. This file was found on justice.gov on {CHECKED_ON}."
    if seen is None:
        checked = "Nothing in this set has been confirmed on justice.gov"
    else:
        checked = f"Only EFTA{seen:08d} of this set was confirmed on justice.gov ({CHECKED_ON})"
    return (
        f"DOJ data set {data_set}. {checked}, so the link may be wrong. A file is named by its "
        "first page: the number of a later page has no file of its own."
    )
