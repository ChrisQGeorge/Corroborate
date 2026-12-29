"""The commands for the public side. `corroborate` with any other first word opens the app."""

import argparse
import sys
from pathlib import Path

from . import site, store

COMMANDS = ("site", "keygen", "sign", "check")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="corroborate")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("site", help="write a read-only website from a collection")
    make.add_argument("--collection", type=Path, required=True, help="collection folder")
    make.add_argument("--out", type=Path, required=True, help="folder to write the site to")
    trust_help = "who may approve (default: ~/.corroborate/trust.toml)"
    make.add_argument("--trust", type=Path, help=trust_help)
    preview_help = "show everything, reviewed or not; not for publishing"
    make.add_argument("--preview", action="store_true", help=preview_help)
    args = parser.parse_args(argv)

    root, out = args.collection.expanduser(), args.out.expanduser()
    trust = (args.trust or Path.home() / ".corroborate" / "trust.toml").expanduser()
    try:
        files = site.build(root, out, trust, args.preview)
    except (store.StoreError, OSError) as error:
        print(f"corroborate: {error}", file=sys.stderr)
        print(
            f"The site in {out} was not updated, or only partly. "
            "Take it down if you removed a key.",
            file=sys.stderr,
        )
        return 1
    print(f"Wrote {len(files)} files to {out}")
    return 0
