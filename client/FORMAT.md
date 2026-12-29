# Collection format 1

A collection is a folder of small TOML files. It can be edited by hand and compared in git.

```
collection.toml
documents/doc-<16 hex digits>.toml
inquiries/inq-<16 hex digits>.toml
```

Files are UTF-8 text. The file name must equal the `id` inside. Ids are random, so that two people
working apart do not choose the same one; line and comment ids are `ln-` or `cm-` and 8 hex digits.
Digits are lower case.

## collection.toml

| Field | Meaning |
|---|---|
| `format` | `1`. A higher number is refused: it was made by a newer version. |
| `title`, `licence`, `note` | Text about the whole collection. |

## Document: a pointer to a source

The source file itself is never stored. The answer to whether the app may get DOJ file hashes is
not part of a collection.

| Field | Meaning |
|---|---|
| `id`, `title` | Required. |
| `url` | Where the original is. Only `http` and `https`. |
| `source_id`, `publisher` | For example a document number, and who released it. |
| `date` | `YYYY`, `YYYY-MM` or `YYYY-MM-DD`. |
| `notes` | Free text. |
| `sha256` | Optional SHA-256 of the original file: 64 hex characters, stored in lower case. |
| `sha256_date` | The day it was taken, `YYYY-MM-DD`. Not allowed without `sha256`. |
| `revision`, `updated` | Set by the app on each save. |

## Inquiry: a question, its evidence and the answer

| Field | Meaning |
|---|---|
| `id`, `title` | Required. The title is the main question. |
| `note` | A caveat shown with the inquiry. |
| `conclusion` | The answer to the main question. |
| `withdrawn` | `true` or `false`. |
| `where` | Where the concluded event happened. |
| `[when]` | `start`, and `end` for a range; dates as above. Leave the table out if unknown. |
| `[[exhibits]]` | `letter` (`A`, `B` ... `ZZ`), `target` (a document or inquiry id), `part` (the page, region or sentence). |
| `[[lines]]` | `id`, `question`, `answer`, `exhibits` (a list of letters). An empty answer is a gap. |
| `[[comments]]` | `id`, `line` (a line id, or empty for the whole inquiry), `by`, `text`. |
| `revision`, `updated` | Set by the app on each save. `updated` is UTC, `YYYY-MM-DDTHH:MM:SSZ`. |

The app may write short lists of tables inline (`exhibits = [{ letter = "A", ... }]`).
Both spellings mean the same.

An exhibit that targets an inquiry stands for that inquiry's conclusion. Inquiries must not cite
each other in a circle.

## Limits

One file: 1,000,000 bytes. One collection: 2,000 files and 50,000,000 bytes. One inquiry: 100
exhibits, 500 lines, 1,000 comments. Short fields: 500 characters, on one line. Long fields:
20,000 characters. Web addresses: 2,000 characters, with no control or invisible characters, and no
`name@` before the host. No text may hold control characters or the characters that reorder text on
screen (U+202A to U+202E, U+2066 to U+2069). Keys nested 32 or more deep are refused.

## Editing by hand

- A file with a mistake, including an unknown field, is listed as a problem and not loaded. The app
  never overwrites it.
- Linked files and files that do not end in `.toml` are ignored. A linked `documents` or
  `inquiries` folder is reported.
- The app keeps an empty file, `.lock`, so that two running copies do not write at once.
- Saving in the app rewrites the whole file, so TOML comments written by hand are lost.
- `revision` and `updated` need not change. A page opened before the edit cannot save over it.

## Versions

When an imported record differs from the local one, ignoring `revision` and `updated`, the higher
`revision` is shown as newer, and equal numbers as "both changed". This is only a hint. The
differences are always shown, and nothing is replaced unless chosen.
