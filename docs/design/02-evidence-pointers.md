# 02 — Evidence pointers and source adapters

- Status: Draft v0.1
- Date: 2026-12-18, revised 2026-12-22 (ADR-0014)
- Parent: SDD D1/D2/D15, FR-4, FR-8, §7.2

## Purpose and scope

This document defines how a pointer refers into a primary source, which source content the application reads, how changes and dead links are detected and how proposed items are submitted. The source-specific statements rest on a survey of source access dated 2026-12-18.

## Requirements

The design serves the following requirements, defined in the SDD: D1, D2, D2a, D3, D10, D15, FR-4, FR-7, FR-8, FR-9, NFR-10 and NFR-11.

## 1. Requirement recap
A pointer lets a reader reach the exact place in a primary source that a statement relies on, without Corroborate storing the source.

There are two tiers of source (ADR-0014) [Accepted]:
- **Trusted sources:** hosts on the trusted-source list, initially `.gov` (which includes the DOJ Epstein Library and SEC EDGAR) and CourtListener (`www.courtlistener.com`). Content may be fetched and shown live.
- **Everything else:** content is never read, parsed, excerpted or stored. A pointer is a link to a page or record, and people verify what it shows.

Decision D2 [Accepted] calls for resolving excerpts from the live source. The source survey found that character offsets into live text work only for CourtListener `plain_text` and SEC EDGAR. The DOJ Epstein Library has no text endpoint: bots get a 302 to an age gate, many files are scans, and files were pulled and re-uploaded in Feb–Mar 2026.

## 2. Pointer anatomy (three layers)

| Layer | Purpose | Example | Sources |
|---|---|---|---|
| **Key** | Survives URL moves | `EFTA00326497`; `cl:docket/4355835/entry/1320`; `edgar:0000950170-24-012345` | all |
| **Locator** | Where within the item | page 4–5; record field `ACRIS.document_id`; Wayback timestamp | all |
| **Anchor** (optional) | Where within the page text, re-findable after shifts | offsets / quote hash / short quote (OD-1) | trusted |
| **Pin** | Detect change | `{content hash, passage hashes, extractor@version, retrieved_at}` | trusted |

## 3. Anchor options (OD-1, open)

Anchors apply to trusted-source text only.

| Option | Stores | Can *locate* the span? | Can *verify* it? | Tension with D1/D2 |
|---|---|---|---|---|
| A. Page-level only | nothing | No (reader scans the page) | No | None. The zero-risk floor. |
| B. Offsets into the project's own extraction | 2 integers + extractor version | Yes, while the extraction is stable | Yes (hash of the span) | Offsets belong to the project's extractor, not the source. Breaks on re-OCR. |
| C. Hashed shingles (W3C TextQuoteSelector, hashed) | hashes of k-word windows + prefix/suffix hashes | Yes: slide a window over the live text and match hashes | Yes | No source text stored. Heavier at view time. |
| D. Short quote selector (exact ≤64 chars + prefix/suffix) | a few words of source text | Yes, robust | Yes | Stores a few words of the source. |

**Recommendation [Proposed]:** C as the default, with A as the fallback when no text is obtainable (scan-only page and OCR not run). D stays off unless the maintainer explicitly accepts storing a few words. C gives everything D gives except human-readable search inside the database.

## 4. Where the text comes from, per source

### Fetching adapters (trusted sources)

| Adapter | Key | Text source at view time | Anchor | Notes |
|---|---|---|---|---|
| `doj` | EFTA ID + page | The project's deterministic PDF-to-text extractor, run on a live fetch. OCR (tesseract, pinned) if no text layer. | C on extracted text; A if extraction is empty | Age-gate-compatible fetch (OD-13); respect crawl-delay 10 s; nothing persisted except hashes and the outcome. |
| `edgar` | accession no. + CIK | Archives HTML/TXT | B or C | 10 req/s; declared User-Agent; server-side only (no CORS). |
| `courtlistener` | docket/entry/doc IDs | `plain_text` through REST v4 | B or C | 5/min, 50/h, 125/day per token (OD-5). |
| `gov` (other `.gov` pages, files and registries) | URL or record ID | Extracted main text of the page, or text extracted from the file | B or C; `record_field` for structured records | "As of" date mandatory for registry records (FAA overwrites daily). |

A URL is classed by its parsed hostname against the trusted-source list (design 04 §3.9), not by the adapter or source named in a proposal, and the same check applies to every redirect. Extraction is sandboxed with size and time caps, and its output is shown as plain text, never as HTML.

### Link formats (not listed)
Each validates a key and builds the URL that a reader opens. They make no request and hold no text. [Proposed]

| Link format | Key | Link | Notes |
|---|---|---|---|
| `wayback` | original URL + 14-digit timestamp | the capture page | An archive link supplied by a person. |
| `registry` (outside `.gov`, e.g. FL Sunbiz) | record ID | the record page | "As of" date, entered by the contributor, is mandatory. |
| `url` (generic) | URL | the URL | Page-level only. |

## 5. Resolution protocol
This protocol applies to trusted-source pointers. For any other pointer `GET /api/pointer/{id}/resolve` returns the link and locator, with no job and no excerpt.

1. `GET /api/pointer/{id}/resolve` returns the locator immediately (link to the source at the page), plus a job ID.
2. The fetching worker (design 04 §3.9) fetches through the adapter, with per-source rate limiting (token bucket per adapter, shared across workers via Valkey).
3. The worker extracts text, compares it with the approved pin (§6), applies the anchor, and computes `verify = ok | moved | changed | missing`.
4. Results go to an **in-memory TTL cache** (Valkey, default 24 h, never persisted to disk, `appendonly no` for this DB). The cached excerpt is served to readers within the TTL, and is dropped when a change to the cited passage is found.
5. Only the verification outcome is written durably (`pointer.last_verified_at`, `last_verify_result`).

Whether a 24 h in-memory cache of source text counts as "storage" under D1 is itself a decision (OD-5).

## 6. Change detection (FR-8)

### Trusted sources
The checker re-verifies every trusted-source pointer on a schedule: priority to recently viewed items, a full sweep weekly, within adapter rate limits.

**What is hashed** [Proposed]. For files (PDF and similar), the sha256 of the bytes. A web page's bytes change on every load, so the hash covers its normalised, extracted main text. In both cases there is also a hash per passage (or page), so a change can be placed without storing source text (ADR-0001). The extractor version is part of the pin. The sha256 of a file is computed on the raw bytes before the file is opened: it goes to the parser for readers only if it matches the approved version, and a mismatched file goes to re-validation instead. The baseline is the version a reviewer approved: a hash cannot show that the first read was already altered, so the reviewer confirms the exact pinned version and is offered an earlier Wayback copy for comparison.

**Outcomes:**
- `moved`: same hash, different listed URL → update `locator_url` through a system CR (auto-merge).
- Content changed, **cited passage unchanged** → record a new `evidence_version`; the item stays approved. [Proposed]
- **Cited passage changed or missing** → the live excerpt is hidden at once, the item is marked "source changed, awaiting re-validation", dependants follow design 03 §7, and a reviewer re-approves against a new pin or rejects. A changed cited passage is never re-pinned automatically. [Accepted]
- `withdrawn` (repeated 404/410, or DOJ withdrawal) → `broken`; the UI shows "withdrawn by source on DATE". **Corroborate never restores withdrawn content.** If DOJ withdrew a file for victim protection, the pointer dies with it, by design (D3).
- **A failed fetch is not a change** (timeout, 403, 429, 5xx, TLS or name error): the status is kept and no excerpt is shown.

**Defacement** [Accepted]. A defaced source shows up as a checksum mismatch, handled as above. A source already defaced at the first read is for the approver to catch. No reputation list, host-wide pause or mass-change heuristic is used.

### All other links [Proposed]
There is no change detection: no content is read, so no hash exists. The only automatic check is whether the link answers, run by the fetching worker through the guarded outbound request of design 04 §3.9.

| Result | Meaning |
|---|---|
| `alive` | a success status, directly or after at most 3 checked redirects |
| `dead` | 404 or 410 on repeated checks, separated in time |
| `unknown` | everything else: 403, 429, 5xx, a timeout, a name or connection failure, a refused address, or a single 404/410 |

Many sites refuse automated requests, so a refusal is never read as dead. A dead link warns reviewers. It never rejects, removes or changes the status of an item. A person who submits a URL sees only `alive`, `dead` or `unknown`: no status text, timing or headers.

Readers report what a link check cannot: a page that does not support the claim, or a harmful one (flags, design 03 §11).

### Link rules [Proposed]
- Only `http` and `https`, on ports 80 and 443.
- Links render with `rel="nofollow ugc noopener noreferrer"` and show their domain.
- Moderators maintain a domain blocklist: a blocked domain cannot be proposed, and existing links to it are not rendered as links.
- A domain with lookalike or internationalised characters shows its ASCII (Punycode) form and a warning.

## 7. Submission of proposed items (D10)
1. A contributor submits a URL, a description and tags. Files are not accepted.
2. The URL is validated against the link rules (§6) and classed against the trusted-source list.
3. The item is `proposed`. The fetching worker fetches a trusted-source item and pins it for review; for any other item nothing is read, and the same worker may record whether the link is alive.
4. A reviewer opens the source and approves, rejects or asks for changes (design 03 §7). Only an approved item can be cited.

The submitter and readers are offered a "save to Wayback" link that their own browser opens, and may add the resulting archive URL to the item. The application, through the same worker, also asks archive.org, a fixed host, to save a copy of each submitted URL [Accepted]. The request is best effort [Proposed mechanics]: it runs apart from the submission, which neither waits for it nor fails with it. Only the archive URL is recorded. The application never stores a copy of a submitted page. After a source changes, the archived copy serves the reviewer as a comparison.

## Open issues

- OD-1: anchor option for trusted-source text (§3, §4).
- OD-5: whether, and for how long, resolved text is cached (§5).
- OD-13: the fetch path through the DOJ age gate (§4). Until it is decided, DOJ pointers are page links only.
- OD-24: further hosts outside `.gov` on the trusted-source list (§4).
