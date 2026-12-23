# ADR-0014: Read source content only from trusted sources

- Status: Accepted (the two tiers, `.gov` as the first trusted entry, liveness check only elsewhere, re-validation when a trusted source changes); matching rules, change-detection mechanics, guards, link rules and flags are proposed
- Date: 2026-12-22

## Context
A contributed URL is chosen by a stranger. Fetching and parsing whatever it points to would make the server read untrusted pages and files and keep material derived from them. Some publishers, government sites first, are trusted enough for live content to be worth that cost. Even those can be altered, including by an attacker who defaces a site.

The closest precedent for everything else is Wikipedia, which leaves "does the source say this" to people (the `{{failed verification}}` tag), keeps a URL blacklist for known bad domains and leaves dead links to a separate bot, InternetArchiveBot.

## Decision
1. **A trusted-source list decides what may be read.** For a listed host the application may fetch content and show it live. The list starts with `.gov`, which includes the DOJ Epstein Library and SEC EDGAR. Other hosts are added one at a time (OD-24; CourtListener is the first candidate). [Accepted]
2. **Every other URL is never read, parsed, excerpted or stored.** The application checks at most that the link is alive. A reviewer approves an item before it can be cited, and users can flag an approved item whose URL does not show what is claimed. [Accepted]
3. **A change on a trusted source requires re-validation.** When the cited passage changes or disappears, the live excerpt is hidden at once and a reviewer approves the item again against a new pin. A changed cited passage is never re-pinned automatically. [Accepted]
4. **The list is exact and lives in the repository.** It changes only through a reviewed pull request. Matching, redirect and address rules are in design 04 §3.9. [Proposed]
5. **Trusted means "may fetch", not "safe content".** Extraction is sandboxed, size and time are capped, and output is rendered as plain text, never as HTML. [Proposed]
6. **Change detection** hashes the bytes of files and the normalised main text of web pages, with a hash per passage, and stores no source text. Signs of a compromised host pause live content for it. Details in design 02 §6. [Proposed]
7. **Liveness check, link rules and flags** follow design 04 §3.9, design 02 §6 and design 03 §11. [Proposed]
8. **Adapters.** DOJ, SEC EDGAR and other listed hosts have fetching adapters. CourtListener (while unlisted), registries outside `.gov`, the Wayback Machine and generic URLs are link formats that make no request. [Proposed]
9. **Archive copies.** The application offers a "save to Wayback" link that the user's own browser opens. Whether the application itself asks archive.org for a copy is open (OD-23; default no).

## Consequences
- Outside the list there are no live excerpts, content hashes or "source changed" detection. User flags and review replace them.
- A hash proves that something changed, not that the change was hostile, and cannot show that the first read was already altered. The baseline is the version a reviewer approved.
- Changes on trusted sources create review work.
- No content from outside the list is stored, so OD-4 (self-storage) is closed as "never".
- OD-1 (anchor) and OD-5 (cache of resolved text) apply to trusted-source text only.
- A mirror of DOJ files on a host outside the list is not a text source.

## Alternatives considered
- Capture each submitted URL through the Internet Archive and hash the bytes (the original ADR-0008 step): reads and processes content from any address.
- Read content from the DOJ library only: simpler and narrower, but gives up live excerpts and change detection for other government publishers.
- A liveness check for nothing at all: dead links are then found only by readers.
