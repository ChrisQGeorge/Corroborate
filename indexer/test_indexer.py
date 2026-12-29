"""Tests against a local fake server with a fake clock. Nothing here leaves the machine."""
import functools, hashlib, io, os, sqlite3, tempfile, threading, time, unittest, zlib
from contextlib import redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import indexer as ix


def obj(number, body):
    return b"%d 0 obj\n%s\nendobj\n" % (number, body)


def tree(pages):
    """Objects 2 and up: a page tree node and its pages."""
    kids = b" ".join(b"%d 0 R" % (3 + i) for i in range(pages))
    node = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, pages)
    return [node] + [b"<< /Type /Page /Parent 2 0 R >>"] * pages


TRAILER = b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"


def pdf(pages, packed=False):
    body = obj(1, b"<< /Type /Catalog /Pages 2 0 R >>")
    if packed:
        table, data = [], b""
        for number, text in enumerate(tree(pages), 2):
            table.append(b"%d %d" % (number, len(data)))
            data += text + b"\n"
        table = b" ".join(table) + b"\n"
        stream = zlib.compress(table + data)
        head = b"<< /Type /ObjStm /First %d >>\nstream\n" % len(table)
        body += obj(99, head + stream + b"\nendstream")
    else:
        body += b"".join(obj(n, t) for n, t in enumerate(tree(pages), 2))
    return b"%PDF-1.7\n" + body + TRAILER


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
                          clock=lambda: self.server.now, sleep=self.sleep,
                          mono=lambda: self.server.now)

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

    def run_sets(self, ranges, *priority):
        """Run until the queue is empty, with data sets small enough to finish."""
        with mock.patch.dict(ix.RANGES, ranges, clear=True):
            self.run_indexer(*priority)

    def test_a_break_of_several_numbers_is_walked(self):
        self.serve(100, pdf(2))
        self.serve(106, pdf(2))
        self.run_sets({1: (100, 108)})
        self.assertEqual(self.numbers(), [100, 102, 103, 104, 105, 106, 108])

    def test_unknown_page_count_asks_the_next_number(self):
        self.serve(100, b"%PDF-unknown")
        self.serve(101, pdf(2))
        self.run_sets({1: (100, 103)})
        self.assertEqual(self.numbers(), [100, 101, 103])
        self.assertEqual(self.rows("next_number, note")[:2],
                         [(None, "page count unknown"), (103, None)])

    def test_nothing_steps_past_the_end_of_a_set(self):
        self.serve(200, pdf(9))
        self.run_sets({1: (100, 102), 2: (200, 204)})
        self.assertEqual(self.numbers(), [100, 101, 102, 200])

    def test_old_database_is_continued_and_a_second_run_adds_nothing(self):
        indexer = self.open()
        with indexer.db:  # as the earlier version left it: chains ended, numbers done
            for number, status, after in ((100, "hashed", 102), (102, "missing", None),
                                          (200, "hashed", None)):
                row = dict.fromkeys(ix.COLUMNS) | {"number": number, "status": status,
                                                   "next_number": after}
                indexer.db.execute(f"INSERT INTO results VALUES ({','.join('?' * len(row))})",
                                   list(row.values()))
                indexer.db.execute("INSERT INTO queue VALUES (?,?,0,'done')", (number, 1))
        indexer.close()
        ranges = {1: (100, 104), 2: (200, 202)}
        self.run_sets(ranges)
        self.assertEqual(sorted(self.numbers()), [103, 104, 201, 202])
        self.run_sets(ranges)
        self.assertEqual((len(self.numbers()), len(self.rows())), (4, 7))

    def test_priority_number_in_the_middle_of_a_file(self):
        self.serve(100, pdf(4))
        self.serve(104, pdf(1))
        self.run_sets({1: (100, 105)}, 102)
        self.assertEqual(self.numbers(), [102, 100, 103, 104, 105])

    def test_a_failed_number_carries_its_chain_on_when_retried(self):
        self.serve(100, b"%PDF-half", Content_Length="20")
        self.serve(100, pdf(2))
        self.run_sets({1: (100, 102)})
        self.assertEqual(self.numbers(), [100])
        self.run_sets({1: (100, 102)})
        self.assertEqual(self.numbers(), [100, 100, 102])

    def test_a_lasting_failure_is_passed_on_the_third_run(self):
        self.serve(100, pdf(2))
        self.serve(102, status=400)
        self.serve(105, pdf(1))
        ranges = {1: (100, 105)}
        self.run_sets(ranges)
        self.run_sets(ranges)
        self.assertEqual(self.numbers(), [100, 102, 102])  # two failures start no walk
        self.run_sets(ranges)
        self.assertEqual(self.numbers()[3:], [102, 103, 104, 105])
        self.assertIn((105, "hashed", hashlib.sha256(pdf(1)).hexdigest()), self.rows())
        out = io.StringIO()
        local = functools.partial(ix.Indexer, base=f"http://127.0.0.1:{self.server.server_port}",
                                  clock=lambda: self.server.now, sleep=self.sleep,
                                  mono=lambda: self.server.now)
        with mock.patch.dict(ix.RANGES, ranges, clear=True), mock.patch.object(
                ix, "Indexer", local), redirect_stderr(out):
            ix.main(["run", self.path])
        self.assertEqual(self.numbers()[7:], [102])  # still retried, nothing else asked again
        self.assertIn("numbers in state failed: 1", out.getvalue())

    def test_a_one_off_failure_is_not_walked_past(self):
        self.serve(100, status=400)
        self.serve(100, pdf(3))
        for _ in range(2):
            self.run_sets({1: (100, 103)})
        self.assertEqual(self.numbers(), [100, 100, 103])

    def test_a_lasting_failure_on_the_last_number_of_a_set(self):
        self.serve(101, b"%PDF-half", Content_Length="20")
        for _ in range(4):
            self.run_sets({1: (100, 101), 2: (200, 200)})
        self.assertEqual(self.numbers(), [200, 100, 101, 101, 101, 101])  # smallest set first

    def test_large_file_is_counted_and_unpacking_is_still_limited(self):
        self.serve(100, pdf(2) + b"%" * (33 * 1024 * 1024) + TRAILER)
        self.run_indexer(100, limit=1)
        self.assertEqual(self.rows("next_number"), [(102,)])
        with mock.patch.object(ix, "UNPACK_CAP", 50):
            self.assertIsNone(ix.count_pages(pdf(2, packed=True)))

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
        self.serve(100, b"%PDF-old")
        self.serve(100, b"%PDF-new")
        self.run_indexer(100, limit=1)
        self.run_indexer(100, limit=1, recheck=True)
        hashes = [hashlib.sha256(b).hexdigest() for b in (b"%PDF-old", b"%PDF-new")]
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
        self.serve(100, status=429)
        with self.assertRaisesRegex(ix.Stop, "429, request limit"):
            self.run_indexer(100, limit=1)
        self.run_indexer(limit=0)
        with self.assertRaisesRegex(ix.Stop, "429, giving up"):
            self.run_indexer(100)
        # the 60 s pause survives the restart, then 60 and 300 as usual
        self.assertEqual([t - 1000 for t in self.times()], [0, 60, 120, 420])

    def test_truncated_body_is_failed_not_hashed_and_retried_next_run(self):
        self.serve(100, b"%PDF-half", Content_Length="20")
        self.serve(100, b"%PDF-complete")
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
        self.assertEqual((ix.count_pages(pdf(4)), ix.count_pages(pdf(4, packed=True))), (4, 4))
        for bad in (b"not a pdf", pdf(2) + b"/Encrypt", pdf(2)[:-len(TRAILER)],
                    pdf(2) + obj(4, b"<< >>"), pdf(2) + obj(2, tree(3)[0])):
            self.assertIsNone(ix.count_pages(bad), bad)

    def test_body_that_is_not_a_pdf_stops_without_a_record(self):
        for body, kind in ((b"\xef\xbb\xbf<!DOCTYPE html>", "application/pdf"), (b"<!-- x --><html>", ""),
                           (b"Access Denied.", "text/plain"), (b'{"blocked":true}', "application/json")):
            self.server.replies.clear()
            self.serve(100, body, Content_Type=kind)
            with self.assertRaisesRegex(ix.Stop, "web page"):
                self.run_indexer(100)
        self.assertEqual(self.rows(), [])

    def test_giving_up_holds_later_runs(self):
        for status, after, wait in ((429, "86400", 86400), (403, "", ix.HOLD),
                                    (503, "Fri, 01 Jan 2100 00:00:00 GMT", 10**9)):
            self.server.replies.clear()
            self.server.seen.clear()
            self.serve(100, status=status, Retry_After=after)
            with self.assertRaisesRegex(ix.Stop, "giving up"):
                self.run_indexer(100)
            with self.assertRaisesRegex(ix.Stop, "requests held"):
                self.run_indexer(100)
            self.assertEqual(len(self.server.seen), 1)
            self.server.now += wait + 1000

    def test_export_during_a_run_does_not_block_it(self):
        self.serve(100, pdf(1))
        self.serve(101, pdf(1))
        self.run_indexer(100, limit=1)
        reader = sqlite3.connect(self.path)
        rows = reader.execute("SELECT * FROM results")
        rows.fetchone()  # a read left open
        self.run_indexer(101, limit=1)
        reader.close()
        self.assertEqual(len(self.rows()), 2)

    def test_bad_headers_do_not_block_the_queue(self):
        self.serve(100, status=302, Location="http://[bad")
        self.serve(101, b"%PDF-x", Content_Length="abc")
        with self.assertRaisesRegex(ix.Stop, "100: redirected"):
            self.run_indexer(100, limit=1)
        indexer = self.open()
        with indexer.db:  # the documented way past a file that stops every run
            indexer.db.execute("UPDATE queue SET state='skipped' WHERE number=100")
        indexer.close()
        self.run_indexer(101, limit=1)
        self.assertEqual([r[:2] for r in self.rows()], [(101, "failed")])
        indexer = self.open()  # the chain carries on past the skipped file
        self.assertIn((101,), indexer.db.execute("SELECT number FROM queue").fetchall())
        indexer.close()

    def test_wall_clock_step_does_not_shorten_the_gap(self):
        now = [0.0]
        indexer = ix.Indexer(self.path, clock=lambda: self.server.now, mono=lambda: now[0],
                             sleep=lambda s: now.__setitem__(0, now[0] + s))
        indexer.wait_turn()
        indexer.stamp()
        self.server.now += 3600
        indexer.wait_turn()
        indexer.close()
        self.assertEqual(now[0], ix.DELAY)

    def test_the_last_definition_of_an_object_wins(self):
        stamped = pdf(1) + obj(3, tree(1)[1]) + TRAILER + obj(3, tree(1)[1]) + TRAILER
        self.assertEqual(ix.count_pages(stamped), 1)
        self.assertEqual(ix.count_pages(pdf(3) + obj(2, tree(1)[0]) + TRAILER), 1)
        self.assertEqual(ix.count_pages(pdf(3, packed=True) + obj(2, tree(2)[0]) + TRAILER), 2)
        linear = pdf(3).replace(b"%PDF-1.7\n", b"%PDF-1.7\n" + obj(9, b"<< /Linearized 1 >>") + TRAILER)
        self.assertEqual(ix.count_pages(linear + obj(2, tree(1)[0]) + TRAILER), 1)
        content = obj(8, b"<< >>\nstream\n" + obj(2, tree(5)[0]) + b"\nendstream")
        self.assertEqual(ix.count_pages(pdf(2) + content), 2)

    def test_hostile_files_give_no_count_quickly(self):
        self.assertIsNone(ix.count_pages(pdf(1).replace(b"/Count 1", b"/Count " + b"9" * 5000)))
        start = time.monotonic()
        for unit in (b"/Type /ObjStm ", b"/Kids [", b"1 0 ", b" ", b"stream\n", b"/Root 1 "):
            ix.count_pages(b"%PDF-1.7\n1 " + unit * (131072 // len(unit)) + TRAILER)
        self.assertLess(time.monotonic() - start, 15)

    def test_bad_priority_file_is_one_line_and_hard_link_is_refused(self):
        file = Path(self.dir.name, "p.txt")
        for data in ("https://x\n".encode(), "101\n".encode("utf-16")):
            file.write_bytes(data)
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                ix.main(["run", self.path, "--priority-file", str(file)])
        self.open().close()
        os.link(self.path, self.path + "2")
        with self.assertRaisesRegex(ix.Stop, "hard link"):
            self.open()


if __name__ == "__main__":
    unittest.main()
