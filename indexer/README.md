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
out by hand: set its `state` to `skipped` in the `queue` table.

Priority files go first, then the data sets from smallest to largest. A file is named
by its first page, so after a PDF with P pages at number N it queues N+P. P is read
from the page tree as the file's last update left it, in memory. This rule,
and the data set ranges in `indexer.py`, are unverified. Where the page count is not
certain the chain ends there and the row says `not resolved`. Nothing is guessed.

Results are only ever added. `--recheck` adds a new row, so a changed file keeps its
old hash too. The results are data under CC0 1.0; the code is under 0BSD.

## Tests

From this directory, against a local fake server:

    python -m unittest -v
