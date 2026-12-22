# ADR-0002: Layered pointer: key + locator + anchor + pin

- Status: Proposed (pending OD-1)
- Date: 2026-12-18

## Context
The 2026-12-18 survey showed live-text offsets only work for CourtListener and SEC EDGAR. DOJ has no text endpoint, an age gate, scans, and re-uploads.

## Decision
Every pointer has a stable key (e.g. EFTA ID), a locator (page or field), an optional anchor (default: hashed text-quote shingles), and a pin (content sha256 + extractor version). DOJ text comes from the project's own deterministic extractor run on a live fetch.

## Consequences
Pointers survive URL moves and detect changes. The extractor and OCR become project code to maintain. Scan-only pages without OCR fall back to page-level.

## Alternatives considered
Character offsets only (fails for DOJ). Short quote selector (stores a few words of the source; acceptable only if the maintainer chooses it under OD-1). archive.org OCR mirror (third-party text, mutable).
