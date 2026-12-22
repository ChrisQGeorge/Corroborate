"""ADR-0001 (no document storage; pointers, not copies) + 01 §1.1/§5 I8 + 02 §5. Proposed seams: app.schema, app.pointers, app.resolver."""
import re

import pytest
from planned_helpers import mark, need

ADR1 = "docs/adr/0001-no-document-storage.md"
SOURCE_TEXT_COLUMNS = re.compile(r"^(content|body_text|full_?text|raw_text|extracted_text|excerpt|document_text|blob|file|pdf|bytes)$", re.I)


@mark(f"{ADR1} + 01 §5 I8: no table has a column that could hold source text")
def test_no_source_text_columns_in_schema():
    TABLES = need("schema", "TABLES")
    offenders = [(t, c) for t, cols in TABLES.items() for c in cols if SOURCE_TEXT_COLUMNS.match(c)]
    assert offenders == []


@mark("docs/design/01-data-model.md §5 I8: anchor.quote_text allowed only if OD-1 selects it, capped at 64 chars; default OFF")
def test_quote_text_anchor_off_by_default_and_capped():
    validate_anchor = need("schema", "validate_anchor")
    with pytest.raises(ValueError):
        validate_anchor({"kind": "quote_text", "exact": "a few words", "prefix": "", "suffix": ""}, allow_quote_text=False)
    assert validate_anchor({"kind": "quote_text", "exact": "x" * 64, "prefix": "", "suffix": ""}, allow_quote_text=True)
    with pytest.raises(ValueError):
        validate_anchor({"kind": "quote_text", "exact": "x" * 65, "prefix": "", "suffix": ""}, allow_quote_text=True)


@mark("docs/design/02-evidence-pointers.md §5.4: resolved excerpts live only in an in-memory TTL cache (default 24h), never on disk")
def test_excerpt_cache_is_ttl_and_memory_only():
    ResolverCache = need("resolver", "ResolverCache")
    now = [1000.0]
    c = ResolverCache(ttl_seconds=86400, clock=lambda: now[0])
    c.set("ptr_1", "excerpt")
    assert c.get("ptr_1") == "excerpt"
    now[0] += 86401
    assert c.get("ptr_1") is None
    assert c.persistent is False
    assert ResolverCache.DEFAULT_TTL_SECONDS == 86400


@mark("docs/design/02-evidence-pointers.md §5.4: the Valkey excerpt DB runs with appendonly no and no RDB snapshots")
def test_valkey_excerpt_db_not_persisted():
    valkey_options = need("resolver", "valkey_options")
    o = valkey_options("excerpts")
    assert o["appendonly"] == "no" and o["save"] == ""


@mark(f"{ADR1}: a fabricated quote cannot be displayed as source text; mismatch against the live text shows nothing")
def test_fabricated_quote_is_not_displayed():
    view_excerpt = need("resolver", "view_excerpt")
    live_text = "the witness stated the meeting took place on tuesday"
    good = {"kind": "quote_hash", "shingles": need("pointers", "make_quote_hash_anchor")(live_text, 12, 38)["shingles"]}
    assert view_excerpt(live_text, good) is not None
    fake = {"kind": "quote_hash", "shingles": ["deadbeef"]}
    assert view_excerpt(live_text, fake) is None


@mark(f"{ADR1}: source corrections propagate: re-resolution after the source changes returns the new text, not a stored copy")
def test_source_corrections_propagate():
    resolve_excerpt = need("resolver", "resolve_excerpt")
    texts = iter(["original sentence here", "corrected sentence here"])

    class Adapter:
        def fetch_text(self, key):
            return next(texts)

    a = Adapter()
    assert "original" in resolve_excerpt(a, "EFTA1", span=(0, 8), use_cache=False)
    assert "corrected" in resolve_excerpt(a, "EFTA1", span=(0, 9), use_cache=False)


@mark("docs/design/00-SDD.md D1/D2 + design 06 §3: restic/pg_dump backups of the data never include a resolver cache")
def test_backup_manifest_excludes_resolver_cache():
    backup_targets = need("ops", "backup_targets")
    assert "valkey:excerpts" not in backup_targets()
    assert "dolt" in backup_targets()
