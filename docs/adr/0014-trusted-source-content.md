# ADR-0014: Read source content only from trusted sources

- Status: Accepted (the two tiers, `.gov` as the first trusted entry, liveness check only elsewhere, re-validation when a trusted source changes); matching rules, change-detection mechanics, guards, link rules and flags are proposed
- Date: 2026-12-22

## Context
A contributed URL is chosen by a stranger. Fetching and parsing whatever it points to would make the server read untrusted pages and files and keep material derived from them. Some publishers, government sites first, are trusted enough for live content to be worth that cost. Even those can be altered, including by an attacker who defaces a site.

The closest precedent for everything else is Wikipedia, which leaves "does the source say this" to people (the `{{failed verification}}` tag), keeps a URL blacklist for known bad domains and leaves dead links to a separate bot, InternetArchiveBot.

## Decision
1. **A trusted-source list decides what may be read.** For a listed host the application may fetch content and show it live. The list starts with `.gov`, which includes the DOJ Epstein Library and SEC EDGAR. Hosts outside `.gov` are named one at a time; CourtListener (`www.courtlistener.com`) is the first. [Accepted]
2. **Every other URL is never read, parsed, excerpted or stored.** The application checks at most that the link is alive. A reviewer approves an item before it can be cited, and users can flag an approved item whose URL does not show what is claimed. [Accepted]
3. **A change on a trusted source requires re-validation.** When the cited passage changes or disappears, the live excerpt is hidden at once and a reviewer approves the item again against a new pin. A changed cited passage is never re-pinned automatically. [Accepted]
4. **The list is exact and lives in the repository.** It changes only through a reviewed pull request. Matching, redirect and address rules are in design 04 §3.9. [Proposed]
5. **Trusted means "may fetch", not "safe content".** Extraction is sandboxed, size and time are capped, and output is rendered as plain text, never as HTML. [Proposed]
6. **Change detection** hashes the bytes of files and the normalised main text of web pages, with a hash per passage, and stores no source text. A file is hashed before it is parsed, and is parsed for readers only when it matches the approved version. Details in design 02 §6. No further machinery is aimed at subtle wording edits: the passage check covers cited text, and a page altered before the first read is left to the reviewer. [Proposed]
7. **Liveness check, link rules and flags** follow design 04 §3.9, design 02 §6 and design 03 §11. [Proposed]
8. **Adapters.** DOJ, SEC EDGAR, CourtListener and other listed hosts have fetching adapters. Registries outside `.gov`, the Wayback Machine and generic URLs are link formats that make no request. [Proposed]
9. **Archive copies.** The application offers a "save to Wayback" link that the user's own browser opens. On submission it also asks archive.org, a fixed host, to save a copy. The request is best effort and never blocks or fails a submission. [Accepted]
10. **Defacement.** A checksum mismatch and approval by a person are the only controls against a defaced source. The application looks up no reputation or malware lists, does not pause a whole host and applies no mass-change heuristic. Listed hosts are presumed safe. The fetch worker is hardened like the other containers (non-root, read-only, capabilities dropped, no secrets, size and time limits), and readers get extracted plain text only, never a relayed page, script or file. [Accepted; not built]
11. **One outbound path.** The ping is a job in the background worker that fetches listed sources, not a separate container or service. That worker is the only application component with outbound network access; the api has none. The address guard is in one shared function that every outbound request must use, and a test asserts that no other code path makes outbound requests. [Accepted; not built]

## Consequences
- Outside the list there are no live excerpts, content hashes or "source changed" detection. User flags and review replace them.
- A hash proves that something changed, not that the change was hostile, and cannot show that the first read was already altered. The baseline is the version a reviewer approved.
- Changes on trusted sources create review work.
- No content from outside the list is stored, so OD-4 (self-storage) is closed as "never".
- A submitted URL is disclosed to the Internet Archive.
- The worker that parses source content also contacts addresses that contributors chose. The address guard and the container hardening apply to it; no network boundary separates the two jobs.
- A source that was already defaced at the first read is caught only by the approver.
- OD-1 (anchor) and OD-5 (cache of resolved text) apply to trusted-source text only.
- A mirror of DOJ files on a host outside the list is not a text source.

## Alternatives considered
- Capture each submitted URL through the Internet Archive and hash the bytes (the original ADR-0008 step): reads and processes content from any address.
- Read content from the DOJ library only: simpler and narrower, but gives up live excerpts and change detection for other government publishers.
- A separate link-checking service: a further container to build and operate for a job the fetching worker can run.
- A liveness check for nothing at all: dead links are then found only by readers.
