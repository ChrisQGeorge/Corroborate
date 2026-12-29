"""A collection as a folder of plain HTML that any web server can host.

All collection text is hostile: templates escape everything, and the pages run no script
and load nothing from elsewhere.
"""

import re
import sys
from pathlib import Path

import jinja2

from . import checks, review, store, timeline, transfer
from .model import DOCUMENT_ID, INQUIRY_ID, Collection, CollectionInfo, by_title, printable

_HERE = Path(__file__).parent
# The second folder is for _badge.html and _status.html, which the app also uses.
_templates = jinja2.Environment(
    loader=jinja2.FileSystemLoader([_HERE / "site_templates", _HERE / "web" / "templates"]),
    autoescape=True,
)
LIST = ".corroborate-site"  # in the output folder: the files this tool wrote there
# The only names it will ever delete, whatever the list says.
_OURS = (
    rf"index\.html|timeline\.html|style\.css|collection\.zip"
    rf"|(inquiries/{INQUIRY_ID}|documents/{DOCUMENT_ID})\.html"
)


def _visible(collection: Collection, published: review.Publication, trust) -> Collection:
    """Published inquiries and the documents they cite. Nothing else reaches the site."""
    inquiries = {i: r for i, r in collection.inquiries.items() if i in published.approvers}
    cited = {exhibit.target for r in inquiries.values() for exhibit in r.exhibits}
    documents = {i: r for i, r in collection.documents.items() if i in cited}
    # Not collection.toml: nobody reviewed it.
    info = CollectionInfo(title=trust.title, licence=trust.licence)
    return Collection(info=info, documents=documents, inquiries=inquiries)


def _render(name: str, **context) -> bytes:
    return _templates.get_template(name).render(context).encode("utf-8")


def _inquiry_page(
    shown: Collection, inquiry_id: str, approvers: list[str], preview: bool, reason: str
) -> bytes:
    _, under = checks.rests_on(shown, inquiry_id)
    return _render(
        "inquiry.html",
        up="../",
        preview=preview,
        reason=reason,
        collection=shown,
        inquiry=shown.inquiries[inquiry_id],
        state=checks.state_of(shown, inquiry_id),
        problems=checks.problems(shown, inquiry_id),
        rests_on=by_title(shown.inquiries[i] for i in under - {inquiry_id}),
        approvers=[key[:16] for key in approvers],
        inquiry_base="",  # for _status.html: its links go to the page next door
        inquiry_suffix=".html",
    )


def _document_page(shown: Collection, document_id: str, preview: bool) -> bytes:
    citing = [shown.inquiries[i] for i in checks.cited_by(shown, document_id)]
    return _render(
        "document.html",
        up="../",
        preview=preview,
        document=shown.documents[document_id],
        citing=[(i, checks.state_of(shown, i.id).label) for i in citing],
    )


def _pages(
    shown: Collection, published: review.Publication, preview: bool, reasons: dict[str, str]
) -> dict[str, bytes]:
    """Every file of the site, by its name inside the output folder."""
    listed = by_title(shown.inquiries.values())
    pages = {
        "index.html": _render(
            "index.html",
            up="",
            preview=preview,
            info=shown.info,
            listed=[(i, checks.state_of(shown, i.id).label) for i in listed],
            reasons=reasons,
            documents=by_title(shown.documents.values()),
        ),
        "timeline.html": _render(
            "timeline.html", up="", preview=preview, entries=timeline.entries(shown)
        ),
        "style.css": (_HERE / "web" / "static" / "style.css").read_bytes(),
        "collection.zip": transfer.zip_bytes(
            shown.info, shown.records.values(), published.statements
        ),
    }
    for inquiry_id in shown.inquiries:
        approvers = published.approvers.get(inquiry_id, [])
        reason = reasons.get(inquiry_id, "")
        page = _inquiry_page(shown, inquiry_id, approvers, preview, reason)
        pages[f"inquiries/{inquiry_id}.html"] = page
    for document_id in shown.documents:
        pages[f"documents/{document_id}.html"] = _document_page(shown, document_id, preview)
    return pages


def _old_files(root: Path, out: Path) -> list[str]:
    """What an earlier build wrote to out. StoreError if out is not safe to build into."""
    for folder in (out, *(out / name for name in store.KINDS)):
        if folder.is_symlink():
            raise store.StoreError(f"{folder} is a link; refusing to write through it.")
    there, source = out.resolve(), root.resolve()
    if there.is_relative_to(source) or source.is_relative_to(there):
        raise store.StoreError("The output folder and the collection must not be inside each other.")
    try:
        if not out.exists() or not any(out.iterdir()):
            return []
        return store._read(out / LIST).decode("utf-8").splitlines()
    except (OSError, ValueError):
        raise store.StoreError(
            f"{out} is not empty and was not made by this command. Choose another folder."
        ) from None


def _replace(out: Path, old: list[str], pages: dict[str, bytes]) -> None:
    """Swap the old site for the new one. No folder and no file of anyone else's is removed."""

    def write_list(names) -> None:
        store._write(out / LIST, "".join(f"{name}\n" for name in sorted(names)).encode())

    ours = {name for name in old if re.fullmatch(_OURS, name)}
    write_list(ours | pages.keys())  # first, so a build cut short can still be cleaned up
    for name in ours:
        try:
            (out / name).unlink(missing_ok=True)
        except OSError as error:
            raise store.StoreError(f"Could not remove {name}: {error.strerror}") from None
    for name, content in pages.items():
        store._write(out / name, content)
        (out / name).chmod(0o644)  # _write makes private files; a web server has to read these
    write_list(pages)


def build(root: Path, out: Path, trust_path: Path, preview: bool) -> list[str]:
    """Write the site and return the names of its files.

    preview shows everything, reviewed or not, with a warning on every page.
    """
    old = _old_files(root, out)
    index = out / "index.html"
    if preview and index.is_file() and b'content="noindex"' not in index.read_bytes():
        raise store.StoreError(f"{out} holds a published site. Put the preview in another folder.")
    collection = store.load_collection(root)
    for error in collection.errors:
        print(printable(f"Left out: {error.file}: {error.message}"), file=sys.stderr)
    reasons = {}
    if preview:
        published = review.Publication()
        if trust_path.is_file():  # with a trust list, say what publishing would leave out
            verdicts = review.judge(root, collection, review.load_trust(trust_path, root))
            reasons = {i: v.reason for i, v in verdicts.items() if v.reason}
        shown = collection.model_copy(update={"errors": []})
    else:
        trust = review.load_trust(trust_path, root)
        published = review.publication(root, collection, trust)
        shown = _visible(collection, published, trust)
    pages = _pages(shown, published, preview, reasons)  # all in memory before anything is touched
    _replace(out, old, pages)
    return sorted(pages)
