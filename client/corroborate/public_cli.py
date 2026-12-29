"""The commands for the public side. `corroborate` with any other first word opens the app."""

import argparse
import getpass
import sys
from pathlib import Path

from . import review, signing, site, store
from .model import printable

COMMANDS = ("site", "keygen", "sign", "check")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="corroborate")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("site", help="write a read-only website from a collection")
    keygen = commands.add_parser("keygen", help="create your signing key")
    sign = commands.add_parser("sign", help="submit, approve or send back an inquiry")
    check = commands.add_parser("check", help="say what would be published, and why not")
    sign.add_argument("kind", choices=signing.KINDS)
    sign.add_argument("inquiry", help="the inquiry's id, inq-...")
    sign.add_argument("--submission", help="which submission, if there are several")
    check.add_argument("inquiry", nargs="?", help="one inquiry's id (default: all)")
    for command in (make, sign, check):
        command.add_argument("--collection", type=Path, required=True, help="collection folder")
    for command in (keygen, sign):
        help_text = "key file (default: ~/.corroborate/key.pem)"
        command.add_argument("--key", type=Path, help=help_text)
    trust_help = "who may approve (default: ~/.corroborate/trust.toml)"
    for command in (make, check):
        command.add_argument("--trust", type=Path, help=trust_help)
    make.add_argument("--out", type=Path, required=True, help="folder to write the site to")
    preview_help = "show everything, reviewed or not; not for publishing"
    make.add_argument("--preview", action="store_true", help=preview_help)
    return parser


def _trust_path(args) -> Path:
    return (args.trust or Path.home() / ".corroborate" / "trust.toml").expanduser()


def _key_path(args) -> Path:
    return (args.key or signing.default_key()).expanduser()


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


def _keygen(args) -> int:
    path = _key_path(args)
    if path.exists() or path.is_symlink():
        raise store.StoreError(f"{path} already exists; it was not touched.")
    passphrase = getpass.getpass("New passphrase (8 characters or more): ")
    if getpass.getpass("The same again: ") != passphrase:
        raise store.StoreError("The two did not match.")
    public = signing.create_key(path, passphrase)
    print(f"Private key: {path}\nKeep it, and the passphrase. Neither can be recovered.")
    print(f'Your public key, for a trust list:\n\n[[key]]\npublic = "{public}"')
    return 0


def _sign(args) -> int:
    root = args.collection.expanduser()
    collection = store.load_collection(root)
    if args.inquiry not in collection.inquiries:
        raise store.StoreError("There is no such inquiry.")
    records = review.reviewed(root, collection, args.inquiry)
    key = _key_path(args)
    if not key.is_file():
        raise store.StoreError(f"There is no key at {key}. Run: corroborate keygen")
    inquiry = collection.inquiries[args.inquiry]
    print(f"You are about to sign: {args.kind}.")
    print(printable(f"Question: {inquiry.title}\nConclusion: {inquiry.conclusion or 'none'}"))
    print("It covers these files:")
    for path in sorted(records):
        print(f"  {path}  {printable(collection.records[Path(path).stem].title)}")
    if review.sent_back(collection, records, review.statements(root, args.inquiry)[0]):
        print("Note: this content has been sent back. A site that trusts that key will not take it.")
    sys.stdout.flush()
    private = signing.load_key(key, getpass.getpass("Passphrase: "))
    expect = review.digest(records)
    name = review.add_statement(
        root, args.kind, args.inquiry, private, args.submission, expect=expect
    )
    print(f"Signed: {name}")
    return 0


def _check(args) -> int:
    root = args.collection.expanduser()
    trust = review.load_trust(_trust_path(args), root)
    collection = store.load_collection(root)
    verdicts = review.judge(root, collection, trust)
    if args.inquiry:
        if args.inquiry not in verdicts:
            raise store.StoreError("There is no such inquiry, or its file is damaged.")
        verdicts = {args.inquiry: verdicts[args.inquiry]}
    status = 1 if any(v.reason for v in verdicts.values()) else 0
    for inquiry_id, verdict in sorted(verdicts.items()):
        result = f"not published: {verdict.reason}" if verdict.reason else "published"
        keys = ", ".join(key[:16] for key in verdict.approvers)
        approved = f"  (approved by {keys})" if keys else ""
        title = printable(collection.inquiries[inquiry_id].title)
        print(f"{inquiry_id}  {result}{approved}  {title}")
    if not args.inquiry and collection.errors:
        for error in collection.errors:
            line = f"Could not check {ascii(error.file)}: {printable(error.message)}"
            print(line, file=sys.stderr)
        return 2
    return status


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    run = {"site": _site, "keygen": _keygen, "sign": _sign, "check": _check}[args.command]
    try:
        return run(args)
    except (store.StoreError, OSError, ValueError) as error:
        print(f"corroborate: {printable(str(error))}", file=sys.stderr)
        return 2 if args.command == "check" else 1
