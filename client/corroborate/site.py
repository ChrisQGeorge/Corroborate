"""Writing a folder of web pages without damaging anything that was there."""

import re
from pathlib import Path

from . import store
from .model import DOCUMENT_ID, INQUIRY_ID

LIST = ".corroborate-site"  # in the output folder: the files this tool wrote there


# The only names it will ever delete, whatever the list says.
_OURS = (
    rf"index\.html|timeline\.html|style\.css|collection\.zip"
    rf"|(inquiries/{INQUIRY_ID}|documents/{DOCUMENT_ID})\.html"
)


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
