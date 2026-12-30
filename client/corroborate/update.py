"""Finding an update on GitHub, and keeping track of which installed version to run.

Each update is a separate environment in ~/.corroborate/app/<version>-<commit>/, built by
installer.py. current.json there says which one to run. Nothing installed is ever changed.

Requests go to GitHub only, over https, without redirects, proxy or login, and only when
the user presses a button.
"""

import http.client
import importlib.metadata
import json
import os
import re
import ssl
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import fetch
from .commit import COMMIT

REPO = "ChrisQGeorge/Corroborate"
ALPHA_BRANCH = "client-alpha-build"
API_HOST = "api.github.com"
ZIP_HOST = "codeload.github.com"
TAG = re.compile(r"v([0-9]{1,5})\.([0-9]{1,5})\.([0-9]{1,5})")
FULL_COMMIT = re.compile(r"[0-9a-f]{40}")
ENVIRONMENT = re.compile(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}-[0-9a-f]{12}(-alpha)?")
JSON_LIMIT = 5_000_000
NOTES_LIMIT = 10_000  # characters of release text shown
LISTED, LATEST = 30, 5  # alpha commits: how many are asked for, and shown if ours is not there
CHECK_SECONDS = 30
UNEXPECTED = "GitHub sent an unexpected answer."


class Failed(Exception):
    """No update. str() is shown to the user."""


class Missing(Failed):
    """GitHub has no such thing."""


@dataclass(frozen=True)
class Offer:
    commit: str
    version: str | None  # a release's version; None for an alpha
    notes: str  # the release text, or the alpha's commit titles
    date: str = ""  # of the alpha's newest commit


@dataclass(frozen=True)
class Running:
    """What this process is."""

    version: str
    commit: str  # "" if unknown
    alpha: bool  # installed by the Get alpha version box


def installed_version() -> str:
    return importlib.metadata.version("corroborate")


def own_commit() -> str:
    return COMMIT if FULL_COMMIT.fullmatch(COMMIT) else ""


def running(app: Path | None) -> Running:
    here = Path(sys.prefix)
    named = ENVIRONMENT.fullmatch(here.name)
    alpha = app is not None and here.parent == app and bool(named and named[1])
    return Running(installed_version(), own_commit(), alpha)


def numbers(version: str) -> tuple[int, ...]:
    """ "1.2.3" as numbers to compare. Anything else counts as the oldest."""
    found = TAG.fullmatch(f"v{version}")
    return tuple(map(int, found.groups())) if found else (0, 0, 0)


def python_in(environment: Path) -> Path:
    if sys.platform == "win32":
        return environment / "Scripts" / "python.exe"
    return environment / "bin" / "python"


def alpha_wanted(app: Path) -> bool:
    """Whether the Get alpha version box was ticked at the last check."""
    return (app / "get-alpha").exists()


def set_alpha_wanted(app: Path, wanted: bool) -> None:
    if wanted:
        (app / "get-alpha").touch()
    else:
        (app / "get-alpha").unlink(missing_ok=True)


def read_current(app: Path) -> dict:
    """current.json, keeping only what has the expected shape.

    {"current": entry, "previous": entry, "failed": name, "failed_backup": path,
    "launcher": identity}, where an entry is {"version": ..., "folder": ...}, with "backup"
    for an alpha whose install copied the collection, or None for the copy that was
    installed by command. "failed_backup" is that path for an alpha that did not start.
    """
    try:
        data = json.loads((app / "current.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        data = {}

    def entry(value):
        if not isinstance(value, dict):
            return None
        version, folder = value.get("version"), value.get("folder")
        if not (isinstance(version, str) and isinstance(folder, str)):
            return None
        return value if ENVIRONMENT.fullmatch(folder) else None

    def text(value):
        return value if isinstance(value, str) else None

    return {
        "current": entry(data.get("current")),
        "previous": entry(data.get("previous")),
        "failed": text(data.get("failed")),
        "failed_backup": text(data.get("failed_backup")),
        "launcher": text(data.get("launcher")),
    }


def write_current(
    app: Path,
    current: dict | None,
    previous: dict | None,
    launcher: str,
    failed: str | None = None,
    failed_backup: str | None = None,
) -> None:
    data = {"current": current, "previous": previous, "launcher": launcher}
    data |= {"failed": failed, "failed_backup": failed_backup}
    temporary = app / f"current.json.{os.getpid()}"
    try:
        temporary.write_text(json.dumps(data), encoding="utf-8")
        os.replace(temporary, app / "current.json")
    finally:
        temporary.unlink(missing_ok=True)  # still there only if something failed


def chosen(app: Path, launcher: str) -> dict | None:
    """The updated environment to run, or None for the launcher's own.

    It was chosen for one launcher. If that has been reinstalled by command since, the
    fresh install wins. Version numbers cannot tell: alphas share one, and leaving alpha
    can go to an older one.
    """
    state = read_current(app)
    current = state["current"]
    ours = current and state["launcher"] == launcher
    return current if ours and python_in(app / current["folder"]).exists() else None


def connect(host: str) -> http.client.HTTPConnection:
    # For tests only: a stand-in on this computer. Nothing but this exact form is accepted.
    test = os.environ.get("CORROBORATE_TEST_GITHUB", "")
    if re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", test):
        return http.client.HTTPConnection(test, timeout=CHECK_SECONDS)
    context = ssl.create_default_context()
    return http.client.HTTPSConnection(host, timeout=CHECK_SECONDS, context=context)


def _limited(response: http.client.HTTPResponse) -> str:
    message = "GitHub is limiting requests from your address. Try again later."
    reset = response.headers.get("X-RateLimit-Reset", "")
    if reset.isascii() and reset.isdigit() and len(reset) <= 12:
        when = datetime.fromtimestamp(int(reset)).strftime("%H:%M")
        message = f"GitHub is limiting requests from your address. Try again after {when}."
    return message


def get(host: str, path: str, limit: int, seconds: int) -> bytes:
    """The body of one GET, whole, within a size and a total time limit."""
    deadline = time.monotonic() + seconds
    connection, timer, body = connect(host), None, bytearray()
    try:
        connection.connect()
        timer = threading.Timer(max(0, deadline - time.monotonic()), fetch._cut, [connection.sock])
        timer.daemon = True
        timer.start()
        agent = f"corroborate/{installed_version()}"
        connection.request("GET", path, headers={"User-Agent": agent})
        response = connection.getresponse()
        if response.status in (403, 429):
            raise Failed(_limited(response))
        if response.status == 404:
            raise Missing(f"{UNEXPECTED} (status 404)")
        if response.status != 200:
            raise Failed(f"{UNEXPECTED} (status {response.status})")
        while chunk := response.read1(64 * 1024):
            body += chunk
            if len(body) > limit:
                raise Failed("What GitHub sent is too large.")
        if response.length:  # bytes promised and not received
            raise Failed("The download was cut off.")
    except (OSError, http.client.HTTPException):
        raise Failed("Could not reach GitHub. Check your internet connection.") from None
    finally:
        if timer:
            timer.cancel()
        connection.close()
    if time.monotonic() >= deadline:
        raise Failed("GitHub took too long.")
    return bytes(body)


def _get_json(path: str):
    try:
        return json.loads(get(API_HOST, path, JSON_LIMIT, CHECK_SECONDS))
    except (ValueError, RecursionError):
        raise Failed(UNEXPECTED) from None


def _printable(text: str) -> str:
    """GitHub's text without the half characters JSON allows, which no page can be made of."""
    return text.encode("utf-8", "replace").decode("utf-8")


def _sha(found) -> str:
    commit = found.get("sha") if isinstance(found, dict) else None
    if not isinstance(commit, str) or not FULL_COMMIT.fullmatch(commit):
        raise Failed(UNEXPECTED)
    return commit


def why_not(version: str | None, commit: str, own: Running) -> str | None:
    """Why this release (or, without a version, this alpha) is not an update, or None."""
    if version is None:
        return (
            f"You already have the newest alpha ({commit[:12]})." if commit == own.commit else None
        )
    if own.alpha:  # leaving alpha: any release will do, even an older one
        return None
    if numbers(version) == numbers(own.version):
        return f"You already have the newest version ({own.version})."
    if numbers(version) < numbers(own.version):
        return f"The newest release ({version}) is older than this copy ({own.version})."
    return None


def _check_release(own: Running) -> Offer:
    """The release with the highest version."""
    releases = _get_json(f"/repos/{REPO}/releases?per_page=100")
    if not isinstance(releases, list):
        raise Failed(UNEXPECTED)
    eligible = []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") is not False:
            continue
        if release.get("prerelease") is not False:
            continue
        tag = release.get("tag_name")
        if isinstance(tag, str) and TAG.fullmatch(tag):
            eligible.append((numbers(tag[1:]), tag, release.get("body")))
    if not eligible:
        kept = " Your alpha stays installed." if own.alpha else ""
        raise Failed(f"No release has been published yet.{kept}")
    _, tag, notes = max(eligible, key=lambda found: found[0])
    if reason := why_not(tag[1:], "", own):
        raise Failed(reason)
    commit = _sha(_get_json(f"/repos/{REPO}/commits/refs/tags/{tag}"))
    notes = _printable(notes[:NOTES_LIMIT]) if isinstance(notes, str) else ""
    return Offer(commit, tag[1:], notes)


def _text(commit, *keys) -> str:
    """One string inside what GitHub says about a commit, or ""."""
    for key in keys:
        commit = commit.get(key) if isinstance(commit, dict) else None
    return _printable(commit) if isinstance(commit, str) else ""


def _check_alpha(own: Running) -> Offer:
    """The newest commit of the alpha branch, with the titles of what is new."""
    try:
        commits = _get_json(f"/repos/{REPO}/commits?sha={ALPHA_BRANCH}&per_page={LISTED}")
    except Missing:
        raise Failed("There is no alpha version at the moment.") from None
    if not isinstance(commits, list) or not commits:
        raise Failed(UNEXPECTED)
    head = _sha(commits[0])
    if reason := why_not(None, head, own):
        raise Failed(reason)
    titles = []
    for item in commits[:LISTED]:
        if _sha(item) == own.commit:
            break
        title = _text(item, "commit", "message").partition("\n")[0]
        titles.append(f"- {title[:200]}")
    else:  # ours is unknown, unrelated or long ago
        titles = titles[:LATEST]
    date = _text(commits[0], "commit", "committer", "date")[:10]
    return Offer(head, None, "\n".join(titles), date)


def check(own: Running, alpha: bool) -> Offer:
    """What can be installed, or Failed saying why nothing."""
    return _check_alpha(own) if alpha else _check_release(own)
