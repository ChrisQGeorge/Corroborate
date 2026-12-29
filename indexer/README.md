# indexer

Records the SHA-256 of the Department of Justice's published Epstein files, so that a
citation can be checked against the original. It keeps no file: bytes pass through the
hash in memory and are dropped. It is separate from the client app. Python 3.11 or
later, standard library only, Linux or Windows.

    python indexer.py run index.db --limit 5
    python indexer.py run index.db --priority EFTA00000333
    python indexer.py run index.db --priority-file cited.txt --recheck
    python indexer.py export index.db > results.csv

It asks `www.justice.gov` only, one request at a time, at least 10 seconds apart, and
sends the cookie that the age page's "Yes" button sets. Run it with one database: the
gap and the lock belong to that file, and a new database remembers no earlier request.

It stops and says why on any redirect, on anything but a PDF where a file was expected,
on 401 or 403, and when 429 or 5xx answers persist. After giving up on a refusal it
sends nothing for six hours, or longer if the server asks. Do not work around a stop.
Stopping it at any point is safe; run the same command again. `--limit` counts every
request. A file that stops every run (a permanent redirect, for example) can be left
out by hand: set its `state` to `skipped` in the `queue` table. The next run carries on
at the number after it.

Priority files go first, then the data sets from smallest to largest. A file is named
by its first page, so after a PDF with P pages at number N it queues N+P. P is read
from the page tree as the file's last update left it, in memory. When a number is
missing, or a file is hashed but its page count is unknown, it queues N+1 and goes on
until it finds a file, so there is no gap. It never goes past the end of the data set.
A long run of missing numbers is normal. A database made by an earlier version is
carried on the same way, without asking again for numbers already done. A failed
request is tried again on every later run. After failing in three runs a number no longer
holds up its data set: the next number is asked too. A run ends by saying how many numbers
are in state `failed`.

A file is held in memory while its pages are counted, whatever its size, so memory use
grows with the largest file. Unpacked object data is limited to 64 MB; past that the
page count is unknown.

Limits:

- The data set ranges in `indexer.py` and the N+P rule are unverified.
- If a file's page count is larger than its numbering, the next file can be jumped over
  and never asked for. A sign of a wrong count is a `missing` row at the number another
  row gives as `next_number`, but a jump that lands on a real file leaves no sign. A
  cited number that turns out to be a file between a row's `number` and `next_number`
  is proof; ask for one with `--priority`.

Results are only ever added. `--recheck` adds a new row, so a changed file keeps its
old hash too. The results are data under CC0 1.0; the code is under 0BSD.

## Tests

From this directory, against a local fake server:

    python -m unittest -v
