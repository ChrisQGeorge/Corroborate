"""The commands for the public side. `corroborate` with any other first word opens the app."""

import argparse
import sys
from pathlib import Path

from . import site, store
from .model import printable

COMMANDS = ("site",)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="corroborate")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("site", help="write a read-only website from a collection")
    make.add_argument("--collection", type=Path, required=True, help="collection folder")
    trust_help = "who may approve (default: ~/.corroborate/trust.toml)"
    make.add_argument("--trust", type=Path, help=trust_help)
    make.add_argument("--out", type=Path, required=True, help="folder to write the site to")
    preview_help = "show everything, reviewed or not; not for publishing"
    make.add_argument("--preview", action="store_true", help=preview_help)
    return parser


def _trust_path(args) -> Path:
    return (args.trust or Path.home() / ".corroborate" / "trust.toml").expanduser()


def _site(args) -> int:
    root, out = args.collection.expanduser(), args.out.expanduser()
    old_site = (out / site.LIST).is_file()
    try:
        files = site.build(root, out, _trust_path(args), args.preview)
    except (store.StoreError, OSError):
        if old_site:
            print(
                f"The site in {out} was not updated, or only partly. "
                "Take it down if you removed a key.",
                file=sys.stderr,
            )
        raise
    written = sum(name.startswith("inquiries/") for name in files)
    total = len(store.load_collection(root).inquiries)
    print(f"Wrote {len(files)} files to {out}, with {written} of {total} inquiries.")
    return 0


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        return _site(args)
    except (store.StoreError, OSError, ValueError) as error:
        print(f"corroborate: {printable(str(error))}", file=sys.stderr)
        return 1
