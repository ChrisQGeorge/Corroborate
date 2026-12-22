# 02 — Evidence pointers and source adapters

- Status: Draft v0.1
- Date: 2026-12-18
- Parent: SDD D1/D2, FR-4, FR-8, §7.2

## Purpose and scope

This document defines how a pointer refers into a primary source, how each source adapter resolves it, how changes are detected and how proposed items are captured. The source-specific statements rest on a survey of source access dated 2026-12-18.

## Requirements

The design serves the following requirements, defined in the SDD: D1, D2, D2a, D3, D10, FR-4, FR-7, FR-8, NFR-10 and NFR-11.

## 1. Requirement recap
A pointer lets a reader reach the exact place in a primary source that a statement relies on, without Corroborate storing the source. Decision D2 [Accepted] calls for character offsets into the source's own live text. The source survey found that this works only for **CourtListener `plain_text`** and **SEC EDGAR**. It does **not** work for the DOJ Epstein Library: there is no text endpoint, bots get a 302 to an age gate, many files are scans, and files were pulled and re-uploaded in Feb–Mar 2026.

## 2. Pointer anatomy (three layers)

| Layer | Purpose | Example |
|---|---|---|
| **Key** | Survives URL moves | `EFTA00326497`; `cl:docket/4355835/entry/1320`; `edgar:0000950170-24-012345` |
| **Locator** | Where within the item | page 4–5; record field `ACRIS.document_id`; Wayback timestamp |
| **Anchor** (optional) | Where within the page/text, re-findable after shifts | offsets / quote hash / short quote (OD-1) |
| **Pin** | Detect change | `{sha256 of fetched bytes, extractor@version, retrieved_at}` |

## 3. Anchor options (OD-1, open)

| Option | Stores | Can *locate* the span? | Can *verify* it? | Tension with D1/D2 |
|---|---|---|---|---|
| A. Page-level only | nothing | No (reader scans the page) | No | None. The zero-risk floor. |
| B. Offsets into the project's own extraction | 2 integers + extractor version | Yes, while the extraction is stable | Yes (hash of the span) | Offsets belong to the project's extractor, not the source. Breaks on re-OCR. |
| C. Hashed shingles (W3C TextQuoteSelector, hashed) | hashes of k-word windows + prefix/suffix hashes | Yes: slide a window over the live text and match hashes | Yes | No source text stored. Heavier at view time. |
| D. Short quote selector (exact ≤64 chars + prefix/suffix) | a few words of source text | Yes, robust | Yes | Stores a few words of the source. |

**Recommendation [Proposed]:** C as the default, with A as the fallback when no text is obtainable (scan-only page and OCR not run). D stays off unless the maintainer explicitly accepts storing a few words. C gives everything D gives except human-readable search inside the database.

## 4. Where the text comes from, per source

| Adapter | Key | Text source at view time | Anchor | Notes |
|---|---|---|---|---|
| `doj` | EFTA ID + page | The project's deterministic PDF-to-text extractor, run on a live fetch. OCR (tesseract, pinned) if no text layer. | C on extracted text; A if extraction is empty | Age-gate-compatible fetch (OD-13); respect crawl-delay 10 s; nothing persisted except the hash outcome. Alternative text source: the archive.org `_djvu.txt` mirror, labelled as third-party. |
| `courtlistener` | docket/entry/doc IDs | `plain_text` field through REST v4 | B or C | Token rate limit 5/min, 50/h, 125/day: live per-view fetch is infeasible at scale (OD-5). |
| `edgar` | accession no. + CIK | Archives HTML/TXT | B or C | 10 req/s; declared User-Agent; server-side only (no CORS). |
| `wayback` | original URL + 14-digit timestamp | Raw capture (`id_`) | C | Used for news and any web page. Captures are immutable in practice. |
| `registry` (NYC ACRIS, NY DOS, FL Sunbiz, FAA) | record ID | Structured fields | `record_field` (no text anchor) | "As of" date mandatory (FAA overwrites daily). |
| `url` (generic) | URL | none | A | Page-level only. |

## 5. Resolution protocol
1. `GET /api/pointer/{id}/resolve` returns the locator immediately (link to the source at the page), plus a job ID.
2. A resolver worker fetches through the adapter, with per-source rate limiting (token bucket per adapter, shared across workers via Valkey).
3. The worker extracts text if the adapter supports it, applies the anchor, and computes `verify = ok | moved | changed | missing`.
4. Results go to an **in-memory TTL cache** (Valkey, default 24 h, never persisted to disk, `appendonly no` for this DB). The cached excerpt is served to readers within the TTL.
5. Only the verification outcome is written durably (`pointer.last_verified_at`, `last_verify_result`).

Whether a 24 h in-memory cache of source text counts as "storage" under D1 is itself a decision (OD-5). Without it, CourtListener limits make live excerpts impossible for more than a handful of readers.

## 6. Change detection (FR-8)
The link checker re-verifies every pointer on a schedule: priority to recently viewed items, a full sweep weekly, within adapter rate limits.
- `moved`: same hash, different URL → update `locator_url` through a system CR (auto-merge).
- `changed`: hash differs, anchor still found → new `evidence_version` with status `changed`, pointer re-pinned through a system CR, reviewers notified.
- `changed`: hash differs, anchor lost → status `broken` on dependants; re-review queue.
- `missing` / `withdrawn` (404/410, or DOJ withdrawal) → `broken`; the UI shows "withdrawn by source on DATE". **Corroborate never restores withdrawn content.** If DOJ withdrew a file for victim protection, the pointer dies with it, by design (D3).

## 7. Capture of proposed items (D10)
1. A contributor submits a URL.
2. The capturer checks Wayback CDX for an existing capture; if none, it calls Save Page Now; then records `capture_ref` and the hash of the captured bytes.
3. If Wayback refuses (robots, auth wall), the item stays `proposed` with `capture_ref = null`. Self-storage is OD-4, which also triggers FR-42 (CSAM hash-matching) and DMCA duties. Default: no self-storage; the item is page-level and unverifiable, and reviewers decide.

## Open issues

- OD-1: anchor option (§3, §4).
- OD-4: self-storage of captures that Wayback cannot make (§7).
- OD-5: whether, and for how long, resolved source text is cached (§5).
- OD-13: the fetch path through the DOJ age gate (§4).
