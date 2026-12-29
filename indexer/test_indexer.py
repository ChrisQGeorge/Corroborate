"""Tests against a local fake server with a fake clock. Nothing here leaves the machine."""
import hashlib, io, tempfile, threading, unittest, zlib
from contextlib import redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import indexer as ix


def pdf(pages, packed=False):
    tree = b"<< /Type /Pages /Count %d >>" % pages + b"<< /Type /Page >>" * pages
    if packed:
        tree = b"<< /Type /ObjStm >>\nstream\n" + zlib.compress(tree) + b"\nendstream"
    return b"%PDF-1.7\n" + tree + b"\n%%EOF"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        number = int(self.path[-12:-4])
        self.server.seen.append((number, self.server.now, dict(self.headers)))
        replies = self.server.replies.get(number, [(404, {}, b"")])
        status, headers, body = replies.pop(0) if len(replies) > 1 else replies[0]
        self.send_response(status)
        for name, value in ({"Content-Length": str(len(body))} | headers).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class IndexerTest(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.seen, self.server.replies, self.server.now = [], {}, 1000.0
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.dir = tempfile.TemporaryDirectory()
        self.path = str(Path(self.dir.name, "index.db"))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.dir.cleanup()

    def serve(self, number, body=b"", status=200, **headers):
        headers = {k.replace("_", "-"): v for k, v in headers.items()}
        self.server.replies.setdefault(number, []).append((status, headers, body))

    def sleep(self, seconds):
        self.server.now += seconds

    def open(self):
        return ix.Indexer(self.path, f"http://127.0.0.1:{self.server.server_port}",
                          clock=lambda: self.server.now, sleep=self.sleep)

    def run_indexer(self, *priority, **kwargs):
        indexer = self.open()
        try:
            indexer.run(priority, **kwargs)
        finally:
            indexer.close()

    def rows(self, columns="number, status, sha256"):
        indexer = self.open()
        rows = indexer.db.execute(f"SELECT {columns} FROM results ORDER BY rowid").fetchall()
        indexer.close()
        return rows

    def numbers(self):
        return [n for n, _, _ in self.server.seen]

    def times(self):
        return [t for _, t, _ in self.server.seen]

    def test_order_chain_headers_and_restart_gap(self):
        self.serve(8409, pdf(3))
        self.serve(8412, pdf(2, packed=True))
        self.run_indexer(100, limit=2)
        self.run_indexer(limit=2)  # a new process resumes where the last one stopped
        # priority, then the smallest data set and its chain, before any other set
        self.assertEqual(self.numbers(), [100, 8409, 8412, 8414])
        self.assertEqual(self.times(), [1000, 1010, 1020, 1030])
        sent = self.server.seen[0][2]
        self.assertEqual((sent["User-Agent"], sent["Cookie"]), (ix.USER_AGENT, ix.COOKIE))
        self.assertEqual(self.rows()[1], (8409, "hashed", hashlib.sha256(pdf(3)).hexdigest()))

    def test_interrupted_run_resumes(self):
        def interrupt(seconds):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            indexer = self.open()
            indexer.sleep = interrupt
            try:
                indexer.run((100, 101))
            finally:
                indexer.close()
        self.run_indexer(100, 101, limit=1)
        self.assertEqual((self.numbers(), self.times()), ([100, 101], [1000, 1010]))

    def test_no_option_changes_the_host_or_delay(self):
        for option in ("--base=http://127.0.0.1", "--host=example.org", "--delay=0"):
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                ix.main(["run", self.path, option])

    def test_recheck_adds_a_row_and_export_lists_both(self):
        self.serve(100, b"old")
        self.serve(100, b"new")
        self.run_indexer(100, limit=1)
        self.run_indexer(100, limit=1, recheck=True)
        hashes = [hashlib.sha256(b).hexdigest() for b in (b"old", b"new")]
        self.assertEqual([r[2] for r in self.rows()], hashes)
        out = io.StringIO()
        ix.export(self.path, out)
        self.assertTrue(all(h in out.getvalue() for h in hashes))

    def test_redirect_and_web_page_stop_without_a_record(self):
        self.serve(100, status=302, Location="https://example.org/age-verify")
        self.serve(100, b"<!DOCTYPE html>", Content_Type="application/pdf")
        self.serve(100, b"check", Content_Type="text/html")
        for reason in ("redirected", "web page", "web page"):
            with self.assertRaisesRegex(ix.Stop, reason):
                self.run_indexer(100)
        self.assertEqual((self.rows(), self.numbers()), ([], [100, 100, 100]))

    def test_refusals_back_off_then_stop_and_count_toward_limit(self):
        for status in (429, 403, 503):
            self.serve(100, status=status)
        self.run_indexer(100, limit=2)
        self.assertEqual(len(self.server.seen), 2)
        self.server.seen.clear()
        self.server.replies.clear()
        self.serve(100, status=429)
        with self.assertRaisesRegex(ix.Stop, "429"):
            self.run_indexer(100)
        first = self.times()[0]
        self.assertEqual([t - first for t in self.times()], [0, 60, 360])

    def test_truncated_body_is_failed_not_hashed_and_retried_next_run(self):
        self.serve(100, b"half", Content_Length="8")
        self.serve(100, b"complete")
        self.run_indexer(100, limit=1)
        self.run_indexer(limit=1)
        self.assertEqual([r[1] for r in self.rows()], ["failed", "hashed"])
        self.assertIsNone(self.rows()[0][2])

    def test_no_range_needs_no_request_and_missing_is_recorded(self):
        self.run_indexer(5600, 100, limit=1)
        self.assertEqual([r[:2] for r in self.rows()], [(5600, "unresolved"), (100, "missing")])
        self.assertEqual(self.numbers(), [100])

    def test_second_process_is_refused(self):
        first = self.open()
        with self.assertRaisesRegex(ix.Stop, "another indexer"):
            self.open()
        first.close()
        self.open().close()

    def test_uncertain_page_counts(self):
        self.assertEqual(ix.count_pages(pdf(4)), 4)
        for bad in (b"not a pdf", pdf(2) + b"<< /Type /Page >>", pdf(2) + b"\n%%EOF",
                    pdf(2) + b"/Encrypt", b"%PDF-1.7 << /Type /Page >>"):
            self.assertIsNone(ix.count_pages(bad), bad)


if __name__ == "__main__":
    unittest.main()
