"""The types every other module shares.

Collection files and imported zips are untrusted, so the limits and patterns live here
and every record is checked the moment it is built. FORMAT.md describes the files.
"""

import re
import secrets
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, model_validator

FORMAT_VERSION = 1

# Limits on what is read from disk or from a zip.
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 2_000
MAX_TOTAL_BYTES = 50_000_000
MAX_ZIP_BYTES = 20_000_000

# Random ids, so two people working apart do not pick the same one. Hex only, because
# Windows and macOS treat file names that differ only in case as the same file.
DOCUMENT_ID = r"doc-[0-9a-f]{16}"
INQUIRY_ID = r"inq-[0-9a-f]{16}"
LINE_ID = r"ln-[0-9a-f]{8}"
COMMENT_ID = r"cm-[0-9a-f]{8}"
LETTER = r"[A-Z]{1,2}"

_PARTIAL_DATE = re.compile(r"[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?")
# The last two ranges reorder text on screen, so it would read differently from what is stored.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def printable(text: str) -> str:
    """For the terminal: a hostile file must not be able to move the cursor or hide lines."""
    return "".join(c if c.isprintable() or c == "\n" else ascii(c)[1:-1] for c in text)


def _clean(text: str) -> str:
    # Browsers send CRLF from text boxes; files always hold LF.
    text = text.replace("\r\n", "\n").strip()
    if _CONTROL.search(text):
        raise ValueError("control characters are not allowed")
    return text


def _one_line(text: str) -> str:
    if "\n" in text or "\t" in text:
        raise ValueError("must be a single line")
    return text


def _date_text(value: object) -> object:
    # A hand editor may leave a date or a year unquoted, which TOML reads as a date or number.
    if type(value) is date:
        return value.isoformat()
    if type(value) is int:
        return str(value)
    return value


def _partial_date(text: str) -> str:
    if not text:
        return text
    if not _PARTIAL_DATE.fullmatch(text):
        raise ValueError("use YYYY, YYYY-MM or YYYY-MM-DD")
    full = {4: f"{text}-01-01", 7: f"{text}-01"}.get(len(text), text)
    date.fromisoformat(full)  # rejects month 13, 30 February
    return text


def _web_url(text: str) -> str:
    # Anything else (javascript:, file:, data:) must never become a link.
    # isprintable refuses control and direction-override characters, which can disguise a link.
    # No "name@" before the host: https://real.site@other.site goes to other.site.
    shape = r"https?://(?![^/?#]*@)[^\s\"'<>\\]+"
    if text and not (text.isprintable() and re.fullmatch(shape, text)):
        raise ValueError("must be an http or https address")
    return text


def _sha256(text: str) -> str:
    text = text.strip().lower()
    if text and not re.fullmatch(r"[0-9a-f]{64}", text):
        raise ValueError("a SHA-256 is 64 hex characters")
    return text


def _timestamp(text: str) -> str:
    if text:
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    return text


Short = Annotated[str, AfterValidator(_clean), AfterValidator(_one_line), Field(max_length=500)]
Title = Annotated[Short, Field(min_length=1)]
Long = Annotated[str, AfterValidator(_clean), Field(max_length=20_000)]
PartialDate = Annotated[str, BeforeValidator(_date_text), AfterValidator(_partial_date)]
Url = Annotated[str, AfterValidator(_web_url), Field(max_length=2_000)]
Timestamp = Annotated[str, AfterValidator(_timestamp)]
Sha256 = Annotated[str, AfterValidator(_sha256)]
DocumentId = Annotated[str, Field(pattern=rf"^{DOCUMENT_ID}$")]
InquiryId = Annotated[str, Field(pattern=rf"^{INQUIRY_ID}$")]
TargetId = Annotated[str, Field(pattern=rf"^({DOCUMENT_ID}|{INQUIRY_ID})$")]
LineId = Annotated[str, Field(pattern=rf"^{LINE_ID}$")]
Letter = Annotated[str, Field(pattern=rf"^{LETTER}$")]


class Strict(BaseModel):
    # Unknown keys are errors, so a typo in a hand-edited file is not silently dropped.
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class CollectionInfo(Strict):
    """collection.toml"""

    format: int = FORMAT_VERSION
    title: Short = ""
    licence: Short = ""
    note: Long = ""


# An upper bound, because Python refuses to print a very long integer.
Revision = Annotated[int, Field(ge=0, le=2**53)]


class Document(Strict):
    """documents/<id>.toml: a pointer to a source. The file itself is never stored."""

    id: DocumentId
    revision: Revision = 0  # 0 = never saved; each save adds 1
    updated: Timestamp = ""
    title: Title
    url: Url = ""
    source_id: Short = ""
    publisher: Short = ""
    date: PartialDate = ""
    notes: Long = ""
    sha256: Sha256 = ""  # of the original file, which is not kept
    sha256_date: PartialDate = ""  # the day it was taken

    @model_validator(mode="after")
    def _dated_hash(self):
        if self.sha256_date and (not self.sha256 or len(self.sha256_date) != 10):
            raise ValueError("sha256_date is a full YYYY-MM-DD, and needs a sha256")
        return self


class Exhibit(Strict):
    letter: Letter
    target: TargetId  # a document, or an inquiry (meaning its conclusion)
    part: Long = ""  # the page, region or sentence that matters


class Line(Strict):
    id: LineId
    question: Annotated[Long, Field(min_length=1)]
    answer: Long = ""
    exhibits: list[Letter] = Field(default_factory=list, max_length=100)

    @property
    def is_gap(self) -> bool:
        return not self.answer


class Comment(Strict):
    id: Annotated[str, Field(pattern=rf"^{COMMENT_ID}$")]
    line: LineId | Literal[""] = ""  # "" = about the whole inquiry
    by: Short = ""
    text: Annotated[Long, Field(min_length=1)]


class When(Strict):
    start: Annotated[PartialDate, Field(min_length=4)]
    end: PartialDate = ""  # "" = not a range

    @model_validator(mode="after")
    def _in_order(self):
        shared = min(len(self.start), len(self.end))
        if self.end and self.end[:shared] < self.start[:shared]:
            raise ValueError("end is before start")
        return self

    @property
    def text(self) -> str:
        return f"{self.start} to {self.end}" if self.end else self.start


class Inquiry(Strict):
    """inquiries/<id>.toml"""

    id: InquiryId
    revision: Revision = 0
    updated: Timestamp = ""
    title: Title  # the main question
    note: Long = ""  # a caveat shown with the inquiry, such as "not checked"
    conclusion: Long = ""
    withdrawn: bool = False
    where: Short = ""  # where the concluded event happened
    when: When | None = None
    exhibits: list[Exhibit] = Field(default_factory=list, max_length=100)
    lines: list[Line] = Field(default_factory=list, max_length=500)
    comments: list[Comment] = Field(default_factory=list, max_length=1_000)

    @model_validator(mode="after")
    def _unique(self):
        for name, keys in (
            ("exhibit letter", [e.letter for e in self.exhibits]),
            ("line id", [line.id for line in self.lines]),
            ("comment id", [c.id for c in self.comments]),
        ):
            if len(keys) != len(set(keys)):
                raise ValueError(f"duplicate {name}")
        return self


Record = Document | Inquiry


class LoadError(Strict):
    file: str  # path inside the collection
    message: str


def by_title(records) -> list:
    """The order every list and export uses."""
    return sorted(records, key=lambda r: (r.title.lower(), r.id))


class Collection(Strict):
    """Everything read from one collection folder or zip. Bad files are listed, not loaded."""

    info: CollectionInfo = Field(default_factory=CollectionInfo)
    documents: dict[str, Document] = Field(default_factory=dict)
    inquiries: dict[str, Inquiry] = Field(default_factory=dict)
    errors: list[LoadError] = Field(default_factory=list)
    # Signed statements, by path. Filled only for zips and imports: see transfer.load_local.
    signatures: dict[str, bytes] = Field(default_factory=dict)

    @property
    def records(self) -> dict[str, Record]:
        return {**self.documents, **self.inquiries}


Label = Literal[
    "withdrawn", "basis withdrawn", "basis missing", "circular", "hypothesis",
    "rests on hypothesis", "unfinished", "complete",
]


class State(Strict):
    """How far an inquiry can be relied on, including everything it cites at any depth."""

    withdrawn: bool = False
    gaps: list[str] = Field(default_factory=list)  # its own unanswered line ids
    hypotheses: list[str] = Field(default_factory=list)  # cited inquiries that have gaps
    withdrawn_basis: list[str] = Field(default_factory=list)  # cited inquiries withdrawn
    missing_basis: list[str] = Field(default_factory=list)  # cited ids not in the collection
    circular: bool = False  # it, or something under it, cites itself
    # It or cited inquiries with no conclusion, or a line using an exhibit that is not there.
    unfinished: list[str] = Field(default_factory=list)

    @property
    def label(self) -> Label:
        """The most serious of the above."""
        if self.withdrawn:
            return "withdrawn"
        if self.withdrawn_basis:
            return "basis withdrawn"
        if self.missing_basis:
            return "basis missing"
        if self.circular:
            return "circular"
        if self.gaps:
            return "hypothesis"
        if self.hypotheses:
            return "rests on hypothesis"
        if self.unfinished:
            return "unfinished"
        return "complete"


class Problem(Strict):
    """A fault of form. Shown to the user; it never blocks saving."""

    code: Literal[
        "undefined-exhibit", "unused-exhibit", "missing-target", "no-conclusion",
        "cited-has-no-conclusion", "orphan-comment", "cycle",
    ]
    message: str


class TimelineEntry(Strict):
    inquiry_id: str
    title: str
    when: When
    where: str
    label: Label


class Change(Strict):
    """A record that exists on both sides with different content."""

    id: str
    title: str
    local_revision: int
    incoming_revision: int
    relation: Literal["newer", "older", "both changed"]  # incoming compared with local
    fields: list[tuple[str, str, str]]  # what differs: (name, the local text, the incoming text)


class ImportPlan(Strict):
    new: list[str] = Field(default_factory=list)  # ids
    same: list[str] = Field(default_factory=list)
    changed: list[Change] = Field(default_factory=list)
    signatures: list[str] = Field(default_factory=list)  # paths of the statements to add
    take_info: bool = False  # the local collection is empty, so it takes the zip's title and notes


def new_id(kind: Literal["doc", "inq", "ln", "cm"]) -> str:
    return f"{kind}-{secrets.token_hex(8 if kind in ('doc', 'inq') else 4)}"


def next_letter(inquiry: Inquiry) -> str:
    """The first letter that no exhibit has and no line still refers to."""
    taken = {e.letter for e in inquiry.exhibits}
    taken.update(letter for line in inquiry.lines for letter in line.exhibits)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for letter in [*alphabet, *(a + b for a in alphabet for b in alphabet)]:
        if letter not in taken:
            return letter
    raise ValueError("no exhibit letters left")
