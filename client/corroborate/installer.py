"""Installing an update in a new folder beside the running copy.

The source of exactly one commit is downloaded from GitHub, and uv builds a complete
environment from its uv.lock, so every dependency (from PyPI) is checked against a
recorded hash. Only after it has started is it written into current.json. On any failure
the version in use stays as it was.
"""

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import zipfile
import zlib
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import store, update
from .update import Failed

ZIP_LIMIT = 50_000_000
UNPACKED_LIMIT = 200_000_000
DOWNLOAD_SECONDS, BUILD_SECONDS = 300, 600
# A commit without these could be installed but never updated or left again.
UPDATER = ("__main__.py", "commit.py", "installer.py", "launch.py", "update.py")


def unpack(archive: Path, target: Path) -> Path:
    """Unpack GitHub's zip and return its one top folder."""
    try:
        with zipfile.ZipFile(archive) as zipped:
            entries = zipped.infolist()
            if sum(entry.file_size for entry in entries) > UNPACKED_LIMIT:
                raise Failed("The download is too large.")
            for entry in entries:
                name = entry.filename
                parts = name.rstrip("/").split("/")
                if "\\" in name or ":" in name or {"", ".", ".."} & set(parts):
                    raise Failed("The download has a file path that is not allowed.")
            zipped.extractall(target)
    # RuntimeError: an encrypted entry, or a compression Python cannot read.
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError):
        raise Failed("The download is not a zip file that can be read.") from None
    tops = list(target.iterdir())
    if len(tops) != 1 or not (tops[0] / "client" / "uv.lock").is_file():
        raise Failed("The download does not hold the app.")
    return tops[0]


def _run(command: list[str], seconds: int, what: str, **options) -> str:
    """Run a program, never through a shell. Its output, or Failed with its last lines."""
    try:
        done = subprocess.run(
            command,
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=seconds,
            **options,
        )
    except subprocess.TimeoutExpired:
        raise Failed(f"{what} took too long.") from None
    if done.returncode:
        last = "\n".join(done.stderr.strip().splitlines()[-8:])
        raise Failed(f"{what} failed.\n{last}")
    return done.stdout.strip()


def build(uv: str, project: Path, environment: Path, version: str, commit: str) -> None:
    """A complete environment from the project's uv.lock, checked before it is used."""
    variables = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(environment)}
    variables.pop("VIRTUAL_ENV", None)
    command = [uv, "sync", "--locked", "--no-dev", "--no-editable", "--no-config"]
    command += ["--project", str(project)]
    _run(command, BUILD_SECONDS, "Installing the new version", env=variables)
    code = (
        "import importlib.metadata, corroborate.installer, corroborate.launch, "
        "corroborate.web.app; from corroborate.update import own_commit; "
        "print(importlib.metadata.version('corroborate'), own_commit())"
    )
    command = [str(update.python_in(environment)), "-I", "-c", code]
    found, _, built = _run(command, 60, "Starting the new version").partition(" ")
    if found != version:
        raise Failed(f"The release is tagged {version} but contains version {found}.")
    if built and built != commit:
        raise Failed("uv installed a different commit from the one that was downloaded.")


def _version(project: Path) -> str:
    """The version an alpha says it has."""
    try:
        data = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
        version = data["project"]["version"]
    except (ValueError, KeyError, TypeError):
        version = None
    if not isinstance(version, str) or not update.TAG.fullmatch(f"v{version}"):
        raise Failed("That commit has no usable version number.")
    return version


def back_up(collection: Path) -> Path:
    """Copy the collection to a new folder beside it. An earlier copy is never touched."""
    source = collection.resolve()
    target = source.with_name(f"{source.name}-backup-{datetime.now():%Y%m%d-%H%M%S}")
    problem = "Could not copy your collection first, so nothing was installed."
    try:
        target.mkdir()  # fails if it exists, so what is removed below is always ours
    except OSError as error:
        raise Failed(f"{problem} {error}") from None
    try:
        with store.locked(source):  # no half-saved record in the copy
            skip = shutil.ignore_patterns(".lock")  # Windows cannot read a locked file
            shutil.copytree(source, target, symlinks=True, ignore=skip, dirs_exist_ok=True)
    except (OSError, shutil.Error, store.StoreError) as error:
        shutil.rmtree(target, ignore_errors=True)
        raise Failed(f"{problem} {str(error)[:500]}") from None
    return target


def _remove_others(app: Path, keep: set[str]) -> None:
    """Old environments and what a killed attempt left behind, as far as they can be removed."""
    for folder in app.iterdir():
        ours = update.ENVIRONMENT.fullmatch(folder.name) or folder.name.startswith("download-")
        if ours and folder.name not in keep and folder != Path(sys.prefix):
            shutil.rmtree(folder, ignore_errors=True)


def install(
    app: Path, uv: str, offer: update.Offer, launcher: str, collection: Path | None
) -> Path | None:
    """Install the offered commit and make it current. On any failure nothing changes.

    Before an alpha, `collection` is copied; the copy's path is returned.
    """
    try:
        app.mkdir(parents=True, exist_ok=True)
        # Held until closed, and dropped by the system if the app dies.
        with closing(sqlite3.connect(app / "update.lock", timeout=0)) as lock:
            try:
                # Not EXCLUSIVE: tries made at the same moment could then all be refused.
                lock.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError:
                raise Failed("Another update is already running.") from None
            return _install(app, uv, offer, launcher, collection)
    except (OSError, sqlite3.Error) as error:
        raise Failed(f"Could not install the update: {error}") from None


def _install(app, uv, offer, launcher, collection) -> Path | None:
    own = update.running(app)
    if reason := update.why_not(offer.version, offer.commit, own):
        raise Failed(reason)
    here = Path(sys.prefix)
    # What current.json names may be newer than this process: another copy updated.
    current = update.chosen(app, launcher)
    if current and current["folder"] != here.name and offer.version:
        newer = update.numbers(current["version"]) >= update.numbers(offer.version)
        if newer and not current["folder"].endswith("-alpha"):
            raise Failed("That version, or a newer one, is already installed.")
    # What to go back to: the environment running now, unless it was installed by command.
    previous = {"version": own.version, "folder": here.name} if here.parent == app else None
    keep = {entry["folder"] for entry in (previous, current) if entry}
    _remove_others(app, keep)
    environment, done = None, False
    try:
        with tempfile.TemporaryDirectory(prefix="download-", dir=app) as temporary:
            archive = Path(temporary) / "source.zip"
            path = f"/{update.REPO}/zip/{offer.commit}"
            archive.write_bytes(update.get(update.ZIP_HOST, path, ZIP_LIMIT, DOWNLOAD_SECONDS))
            project = unpack(archive, Path(temporary) / "source") / "client"
            if not all((project / "corroborate" / name).is_file() for name in UPDATER):
                raise Failed("That commit has no updater, so it cannot be installed.")
            version = offer.version or _version(project)
            channel = "" if offer.version else "-alpha"
            name = f"{version}-{offer.commit[:12]}{channel}"
            # Never build into the environment that is running, or the one already chosen.
            if name == here.name or (current and name == current["folder"]):
                raise Failed("That is already installed.")
            environment = app / name
            shutil.rmtree(environment, ignore_errors=True)
            build(uv, project, environment, version, offer.commit)
        entry = {"version": version, "folder": name}
        copy = back_up(collection) if offer.version is None and collection else None
        if copy:
            entry["backup"] = str(copy)
        update.write_current(app, entry, previous, launcher)
        done = True
    finally:
        if environment and not done:
            shutil.rmtree(environment, ignore_errors=True)
    _remove_others(app, {name, previous["folder"]} if previous else {name})
    return copy
