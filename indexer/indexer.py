#!/usr/bin/env python3
"""Record the SHA-256 of DOJ disclosure PDFs without keeping the files."""
import argparse, csv, email.utils, hashlib, http.client, os, re, sqlite3, sys, time, zlib
import urllib.error, urllib.request

BASE = "https://www.justice.gov"  # only tests replace it, from code
DELAY = 10  # seconds between requests (robots.txt Crawl-delay)
BACKOFF = (60, 300)  # waits after 429/5xx; the next refusal stops the run
MAX_RETRY_AFTER = 900  # a longer wait is never slept through
HOLD = 6 * 3600  # no requests for this long after giving up
PAGE_CAP = 32 * 1024 * 1024  # larger files are hashed but their pages are not counted
USER_AGENT = "corroborate-indexer/0.1"
COOKIE = "justiceGovAgeVerified=true"  # what the age page's "Yes" button sets

# Data set: first and last file number, inclusive. UNVERIFIED third-party figures.
RANGES = {1: (1, 3158), 2: (3159, 3857), 3: (3858, 5586), 4: (5705, 8320), 5: (8409, 8528),
          6: (8529, 8998), 7: (9016, 9664), 8: (9676, 39023), 9: (39025, 1262781),
          10: (1262782, 2205654), 11: (2205655, 2730264), 12: (2730265, 2858497)}

COLUMNS = ("number", "data_set", "link", "sha256", "size", "last_modified", "etag",
           "checked", "status", "next_number", "note")
NOT_PRIORITY = 1 << 30
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS results ({", ".join(COLUMNS)});
CREATE TABLE IF NOT EXISTS queue (number INTEGER PRIMARY KEY, rank, set_size, state);
CREATE TABLE IF NOT EXISTS last_request (id INTEGER PRIMARY KEY, at REAL);
CREATE TABLE IF NOT EXISTS hold (id INTEGER PRIMARY KEY, until REAL);
"""


class Stop(Exception):
    """The run must end and a person should look."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def http_error_302(self, *args):
        return None  # the redirect becomes an HTTPError; Location is never parsed

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def data_set(number):
    return next((s for s, (a, b) in RANGES.items() if a <= number <= b), None)


def count_pages(pdf):
    """Page count of a PDF held in memory, or None unless it is certain."""
    if not pdf.startswith(b"%PDF-") or b"/Encrypt" in pdf:
        return None
    if pdf.count(b"%%EOF") != (2 if b"/Linearized" in pdf[:1024] else 1):
        return None  # updated in place: old page objects may still be present
    text, room, pos = [], PAGE_CAP, 0
    # Stream contents are not searched, except compressed object streams, which are inflated.
    for m in re.finditer(rb"(?<!end)stream\r?\n", pdf):
        if m.start() < pos:
            continue
        head, end = pdf[pos:m.start()], pdf.find(b"endstream", m.end())
        if end < 0:
            return None
        text.append(head)
        pos = end + len(b"endstream")
        if not re.search(rb"/Type\s*/ObjStm\b", head[head.rfind(b" obj") + 1:]):
            continue
        inflater = zlib.decompressobj()
        try:
            text.append(inflater.decompress(pdf[m.end():end], room))
        except zlib.error:
            return None
        room -= len(text[-1])
        if room <= 0 or not inflater.eof:
            return None
    text = b"\n".join([*text, pdf[pos:]])
    pages = len(re.findall(rb"/Type\s*/Page(?![A-Za-z])", text))
    # The page tree's total must agree. Bounded repeats keep hostile files fast.
    totals = re.findall(rb"/Type\s*/Pages\b[^>]{0,2000}?/Count\s+(\d{1,7})(?!\d)", text)
    totals += re.findall(rb"/Count\s+(\d{1,7})(?!\d)[^>]{0,2000}?/Type\s*/Pages\b", text)
    return pages if pages and totals and max(map(int, totals)) == pages else None


def retry_after(value, now):
    """Seconds asked for by a Retry-After header: a number or an HTTP date."""
    try:
        if re.fullmatch(r"[0-9]+", value):
            return int(value[:10])
        return max(0, email.utils.parsedate_to_datetime(value).timestamp() - now)
    except (TypeError, ValueError, OverflowError):
        return 0


class Indexer:
    def __init__(self, path, base=BASE, clock=time.time, sleep=time.sleep, mono=time.monotonic):
        path = os.path.realpath(path)
        if os.path.exists(path) and os.stat(path).st_nlink > 1:
            raise Stop("the database has a second hard link, so its lock cannot protect it")
        self.base, self.clock, self.sleep, self.mono = base, clock, sleep, mono
        self.ready = None  # monotonic time before which this process sends nothing
        # One process per database. The OS drops this lock if the process dies.
        self.lock = sqlite3.connect(path + ".lock", timeout=0, isolation_level=None)
        try:
            self.lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            self.lock.close()
            raise Stop("another indexer is using this database") from None
        self.db = sqlite3.connect(path, timeout=60)
        self.db.execute("PRAGMA journal_mode=WAL")  # an export does not block the writer
        self.db.executescript(SCHEMA)
        no_proxy = urllib.request.ProxyHandler({})  # ignore proxy environment variables
        self.opener = urllib.request.build_opener(no_proxy, NoRedirect)
        self.requests, self.limit = 0, None

    def close(self):
        self.db.close()
        self.lock.close()

    def queue(self, number, rank=NOT_PRIORITY):
        s = data_set(number)
        row = (number, rank, RANGES[s][1] - RANGES[s][0] if s else 0, "pending")
        self.db.execute("INSERT OR IGNORE INTO queue VALUES (?,?,?,?)", row)

    def run(self, priority=(), limit=None, recheck=False, skip=()):
        self.requests, self.limit = 0, limit
        with self.db:
            self.db.execute("UPDATE queue SET state='pending' WHERE state='failed'")
            for first, _ in RANGES.values():
                self.queue(first)
            for rank, number in enumerate(priority):
                self.queue(number, rank)
                self.db.execute("UPDATE queue SET rank=?, state=CASE WHEN ? THEN 'pending' "
                                "ELSE state END WHERE number=?", (rank, recheck, number))
            for number in skip:
                self.queue(number)
                self.db.execute("UPDATE queue SET state='skipped' WHERE number=?", (number,))
        errors = 0
        while True:
            row = self.db.execute("SELECT number FROM queue WHERE state='pending' "
                                  "ORDER BY rank, set_size, number").fetchone()
            if row is None or (data_set(row[0]) and self.requests == self.limit):
                return
            result = self.check(row[0])
            if result is None:  # request limit reached between retries
                return
            self.save(result)
            errors = errors + 1 if result["status"] == "failed" else 0
            if errors == 3:
                raise Stop(f"three failures in a row, last: {result['note']}")

    def wait_turn(self):
        if self.ready is None:
            now = self.clock()
            last = self.db.execute("SELECT at FROM last_request").fetchone()
            held = self.db.execute("SELECT until FROM hold").fetchone()
            left = held[0] - now if held else 0
            if left > MAX_RETRY_AFTER:
                raise Stop(f"earlier refusal: requests held for {left / 3600:.1f} more hours")
            gap = min(last[0], now) + DELAY - now if last else 0  # min: clock may have moved back
            self.ready = self.mono() + max(gap, left)
        while (wait := self.ready - self.mono()) > 0:
            self.sleep(wait)

    def stamp(self, pause=0):
        """Start the next gap now, or a longer one after a refusal. Both outlive the process."""
        self.ready = self.mono() + max(DELAY, pause)
        with self.db:
            self.db.execute("REPLACE INTO last_request VALUES (1, ?)", (self.clock(),))
            if pause:
                self.db.execute("REPLACE INTO hold VALUES (1, ?)", (self.clock() + pause,))

    def check(self, number):
        s = data_set(number)
        result = dict.fromkeys(COLUMNS) | {"number": number, "data_set": s}
        if s is None:
            return result | {"status": "unresolved", "note": "number is in no data set"}
        path = f"/epstein/files/DataSet%20{s}/EFTA{number:08d}.pdf"
        result["link"] = BASE + path
        headers = {"User-Agent": USER_AGENT, "Cookie": COOKIE}
        for backoff in (*BACKOFF, None):
            if self.requests == self.limit:
                return None
            self.wait_turn()
            self.requests += 1
            self.stamp()  # before sending, so an interrupted request still counts
            try:
                request = urllib.request.Request(self.base + path, headers=headers)
                with self.opener.open(request, timeout=60) as response:
                    return result | self.read(number, response)
            except urllib.error.HTTPError as e:
                e.close()
                if 300 <= e.code < 400:
                    to = e.headers.get("Location", "").split("?")[0][:200]
                    raise Stop(f"{number}: redirected ({e.code}) to {to!r}, not followed") from None
                if e.code in (404, 410):
                    return result | {"status": "missing", "note": "not resolved: missing"}
                if e.code not in (401, 403, 429) and e.code < 500:
                    return result | {"status": "failed", "note": f"HTTP {e.code}"}
                after = retry_after(e.headers.get("Retry-After", ""), self.clock())
                if e.code in (401, 403) or backoff is None or after > MAX_RETRY_AFTER:
                    self.stamp(max(HOLD, after))  # a block or challenge is never retried
                    raise Stop(f"{number}: HTTP {e.code}, giving up") from None
                self.stamp(max(backoff, after))
                if self.requests == self.limit:
                    raise Stop(f"{number}: HTTP {e.code}, request limit used up") from None
                continue
            except (OSError, ValueError, http.client.HTTPException) as e:
                return result | {"status": "failed", "note": type(e).__name__}
            finally:
                if self.ready < self.mono() + DELAY:  # keep a longer refusal pause
                    self.stamp()  # the next gap starts when this request ends

    def read(self, number, response):
        digest, size, kept = hashlib.sha256(), 0, bytearray()
        length = response.headers.get("Content-Length")
        kind = response.headers.get("Content-Type", "").lower()
        chunk = response.read(65536)
        if "html" in kind or chunk and not chunk.startswith(b"%PDF-"):
            raise Stop(f"{number}: got a web page instead of a file (age page or bot check?)")
        while chunk:
            digest.update(chunk)
            size += len(chunk)
            if size <= PAGE_CAP:
                kept += chunk
            chunk = response.read(65536)
        if response.status != 200 or response.headers["Content-Encoding"] not in (None, "identity"):
            return {"status": "failed", "note": "unexpected status or encoding"}
        if not size or not response.chunked and str(size) != length:
            return {"status": "failed", "note": "empty, truncated or length unknown"}
        pages = count_pages(bytes(kept)) if size <= PAGE_CAP else None
        return {"status": "hashed", "sha256": digest.hexdigest(), "size": size,
                "etag": response.headers["ETag"], "last_modified": response.headers["Last-Modified"],
                "next_number": number + pages if pages else None,
                "note": None if pages else "next file not resolved: page count unknown"}

    def save(self, result):
        """Add the result and advance the queue in one transaction. Rows are never updated."""
        result["checked"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock()))
        with self.db:
            self.db.execute(f"INSERT INTO results VALUES ({','.join('?' * len(COLUMNS))})",
                            [result[c] for c in COLUMNS])
            state = "failed" if result["status"] == "failed" else "done"
            self.db.execute("UPDATE queue SET state=? WHERE number=?", (state, result["number"]))
            if result["next_number"]:
                self.queue(result["next_number"])


def export(path, out):
    """Write every result as CSV, reading the database read-only."""
    uri = "file:" + urllib.request.pathname2url(os.path.realpath(path)) + "?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    writer.writerows(db.execute("SELECT * FROM results ORDER BY number, rowid"))
    db.close()


def file_number(text):
    match = re.fullmatch(r"(?:EFTA)?(\d{1,8})(?:\.pdf)?", text.strip(), re.I)
    if not match:
        raise argparse.ArgumentTypeError(f"not a file number: {text!r}")
    return int(match[1])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="hash queued files")
    run.add_argument("database")
    run.add_argument("--limit", type=int, help="most requests to make in this run")
    run.add_argument("--priority", type=file_number, nargs="+", default=[], metavar="NUMBER")
    run.add_argument("--priority-file", help="text file, one file number per line")
    run.add_argument("--recheck", action="store_true", help="fetch the priority files again")
    run.add_argument("--skip", type=file_number, nargs="+", default=[], help="never fetch these")
    commands.add_parser("export", help="print the results as CSV").add_argument("database")
    args = parser.parse_args(argv)
    if args.command == "export":
        sys.stdout.reconfigure(newline="")
        return export(args.database, sys.stdout)
    if args.limit is not None and args.limit < 0:
        parser.error("--limit cannot be negative")
    priority = args.priority
    if args.priority_file:
        try:
            with open(args.priority_file, encoding="utf-8-sig") as f:
                priority += [file_number(x) for x in f if x.strip() and x.strip()[0] != "#"]
        except (OSError, UnicodeError, argparse.ArgumentTypeError) as e:
            parser.error(f"--priority-file (UTF-8, one number per line): {e}")
    try:
        indexer = Indexer(args.database)
        try:
            indexer.run(priority, args.limit, args.recheck, args.skip)
        finally:
            print(f"requests made: {indexer.requests}", file=sys.stderr)
            indexer.close()
    except Stop as stop:
        sys.exit(f"STOPPED: {stop}")
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
