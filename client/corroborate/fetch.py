"""Getting the SHA-256 of one cited DOJ file. The other outbound requests are in update.py.

It goes to www.justice.gov only, over https, and only after the user has said yes. The
address is built from the file number, never taken from a document's web address. The file
is hashed as it arrives and is never written to disk or looked into.
"""

import hashlib
import http.client
import logging
import queue
import socket
import sqlite3
import ssl
import threading
import time
import tomllib
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path

from . import checks, doj, store
from .model import Collection, Document

GAP = 10  # seconds between requests, as justice.gov's robots.txt asks
SOCKET_TIMEOUT = 60
TIME_LIMIT = 30 * 60  # for one whole file
SIZE_LIMIT = 1_000_000_000
HEADERS = {
    "User-Agent": "corroborate/0.1",
    "Cookie": "justiceGovAgeVerified=true",  # what "Yes" on DOJ's age page sets
}


def connect() -> http.client.HTTPSConnection:
    # http.client uses no proxy and follows no redirect. The default context verifies TLS.
    return http.client.HTTPSConnection(
        doj.HOST, timeout=SOCKET_TIMEOUT, context=ssl.create_default_context()
    )


class Failed(Exception):
    """No hash. str() is shown to the user."""


def _refusal(response: http.client.HTTPResponse) -> str:
    """Why this answer cannot be the file, or ""."""
    if response.status == 404:
        return (
            "justice.gov has no file at this address (404). The number may be a later page "
            "of a file, or be in another data set."
        )
    if response.status != 200:
        return f"justice.gov did not send the file (status {response.status}). Try again later."
    if not response.headers.get("Content-Type", "").startswith("application/pdf"):
        return "justice.gov sent a web page instead of the file."
    if not response.chunked and response.length is None:
        return "justice.gov did not say how long the file is, so a cut-off copy could not be told."
    if (response.length or 0) > SIZE_LIMIT:
        return "The file is larger than this app will get."
    return ""


def _hash_body(response: http.client.HTTPResponse) -> str:
    digest, size, start = hashlib.sha256(), 0, b""
    expected = response.length  # counts down as the body is read
    while chunk := response.read1(1024 * 1024):
        size += len(chunk)
        start += chunk[: 5 - len(start)]
        if size > SIZE_LIMIT:
            raise Failed("The file is larger than this app will get.")
        digest.update(chunk)
    if expected is not None and size != expected:
        raise Failed("The download was cut off.")
    if start != b"%PDF-":
        raise Failed("What justice.gov sent is not a PDF.")
    return digest.hexdigest()


def _cut(sock: socket.socket) -> None:
    """End a connection from another thread, so that a read waiting on it returns."""
    try:
        # The plain socket's shutdown: SSLSocket's own would drop TLS under a running read.
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except OSError:
        pass  # already closed


def download_hash(number: int, connect=connect) -> str:
    """The SHA-256 of the file with this number. Failed if it cannot be had whole."""
    path = doj.path_of(number)
    if path is None:
        raise Failed("This number is in no known data set.")
    # One limit for the whole request. The socket's own timeout starts again with every
    # byte, so a sender dripping headers or chunk framing would never reach it.
    deadline = time.monotonic() + TIME_LIMIT
    connection, timer, sha256, failure = connect(), None, "", None
    try:
        connection.connect()
        # Kept here: http.client lets go of it when the answer says "close".
        timer = threading.Timer(max(0, deadline - time.monotonic()), _cut, [connection.sock])
        timer.daemon = True
        timer.start()
        connection.request("GET", path, headers=HEADERS)
        response = connection.getresponse()
        if refusal := _refusal(response):
            raise Failed(refusal)
        sha256 = _hash_body(response)
    except Failed as error:
        failure = error
    except (OSError, http.client.HTTPException):
        failure = Failed("Could not get the whole file from justice.gov.")
    finally:
        if timer:
            timer.cancel()
        connection.close()
    # A cut connection can look like a complete answer, so the clock has the last word.
    if time.monotonic() >= deadline:
        raise Failed("Getting the file took too long.")
    if failure:
        raise failure
    return sha256


@contextmanager
def turn(settings: Path, gap: float):
    """Wait to be the only request of this user, `gap` seconds after the last one.

    Two files beside the settings carry this across running copies and restarts: a lock,
    which the system drops if the app dies, and the time of the last request.
    """
    stamp = settings.with_name(settings.name + ".last-request")
    lock = sqlite3.connect(settings.with_name(settings.name + ".lock"), timeout=1)
    with closing(lock):
        while True:
            try:
                lock.execute("BEGIN EXCLUSIVE")
                break
            except sqlite3.OperationalError as error:
                if "locked" not in str(error):
                    raise
        try:
            last = float(stamp.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            last = 0.0
        # Never longer than the gap, whatever the computer's clock has done since.
        time.sleep(min(gap, max(0, last + gap - time.time())))
        # Written before the request too, in case the app is closed during it.
        stamp.write_text(str(time.time()), encoding="utf-8")
        try:
            yield
        finally:
            stamp.write_text(str(time.time()), encoding="utf-8")


def wants_hash(collection: Collection, document: Document) -> bool:
    """A cited document with a usable DOJ number and no hash."""
    number = doj.number_of(document.source_id)
    return (
        not document.sha256
        and number is not None
        and doj.path_of(number) is not None
        and bool(checks.cited_by(collection, document.id))
    )


class Fetcher:
    """Holds the user's answer and gets hashes one at a time in the background.

    The answer is kept in a settings file of this user, not in the collection, so that no
    export or import carries it. With no settings file nothing is ever requested.
    """

    def __init__(self, root: Path, settings: Path | None, connect=connect, gap: float = GAP):
        self.root, self.settings, self.connect, self.gap = root, settings, connect, gap
        self.status: dict[str, str] = {}  # document id to what happened, in plain words
        self.waiting: set[str] = set()  # asked for before the user had answered
        self._queued: set[str] = set()
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None

    def consent(self) -> bool | None:
        """True, False, or None if there is no readable answer."""
        if self.settings is None:
            return None
        try:
            answer = tomllib.loads(self.settings.read_text(encoding="utf-8")).get("doj_fetch")
        except (OSError, ValueError):
            return None
        return answer if isinstance(answer, bool) else None

    def set_consent(self, yes: bool) -> None:
        if self.settings is None:
            raise store.StoreError("This copy of the app has nowhere to keep the answer.")
        try:
            self.settings.write_text(f"doj_fetch = {str(yes).lower()}\n", encoding="utf-8")
        except OSError as error:
            raise store.StoreError(f"Could not save your answer: {error.strerror}") from None
        waiting, self.waiting = self.waiting, set()
        if yes:
            for document_id in sorted(waiting):
                self.request(document_id)

    @property
    def asking(self) -> bool:
        return bool(self.waiting) and self.consent() is None

    def request(self, document_id: str) -> None:
        """The user saved or asked for this document. Returns at once."""
        if self.settings is None:
            return
        collection = store.load_collection(self.root)
        document = collection.documents.get(document_id)
        if document is None or not wants_hash(collection, document):
            return
        answer = self.consent()
        if answer is None:
            self.waiting.add(document_id)
        if not answer:
            return
        with self._lock:
            if document_id in self._queued:
                return
            self._queued.add(document_id)
            self.status[document_id] = "Waiting to get the hash from justice.gov."
            self._queue.put(document_id)
            if self._worker is None:
                self._worker = threading.Thread(target=self._work, daemon=True)
                self._worker.start()

    def wait(self) -> None:
        """Block until nothing is queued."""
        self._queue.join()

    def _work(self) -> None:
        while True:
            document_id = self._queue.get()
            try:
                self.status[document_id] = self._get(document_id)
            except store.StoreError as error:
                self.status[document_id] = f"The hash was not recorded. {error}"
            except Exception:
                logging.getLogger(__name__).exception("getting a hash failed")
                self.status[document_id] = "Something went wrong. See the terminal."
            finally:
                with self._lock:
                    self._queued.discard(document_id)
                self._queue.task_done()

    def _get(self, document_id: str) -> str:
        try:
            with turn(self.settings, self.gap):
                return self._get_now(document_id)
        except (OSError, sqlite3.Error):
            logging.getLogger(__name__).exception("could not take a turn")
            return "Nothing was requested: the app could not keep its requests apart."

    def _get_now(self, document_id: str) -> str:
        # Looked at again here: things may have changed while this waited its turn.
        collection = store.load_collection(self.root)
        document = collection.documents.get(document_id)
        if not self.consent() or document is None or not wants_hash(collection, document):
            return ""
        number = doj.number_of(document.source_id)
        self.status[document_id] = "Getting the file from justice.gov to take its hash."
        try:
            sha256 = download_hash(number, self.connect)
        except Failed as error:
            return str(error)
        document = store.load_collection(self.root).documents.get(document_id)
        if document is None or document.sha256 or doj.number_of(document.source_id) != number:
            return "The document changed in the meantime, so nothing was recorded."
        new = document.model_copy(
            update={"sha256": sha256, "sha256_date": date.today().isoformat()}
        )
        store.save_record(self.root, new, store.version_of(document))
        return "The hash was taken from justice.gov and recorded."
