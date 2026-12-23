"""ADR-0002/0007 + docs/design/02-evidence-pointers.md. Proposed seams: app.pointers, app.catalog, route /api/pointer/{id}/resolve."""
import pytest
from planned_helpers import ID, mark, need
from starlette.testclient import TestClient

D2 = "docs/design/02-evidence-pointers.md"


@mark(f"{D2} §5 Resolution protocol: GET /api/pointer/{{id}}/resolve returns the locator immediately plus a job ID")
def test_resolve_route_returns_locator_and_job():
    from app.main import app
    r = TestClient(app, base_url="http://corroborate.test").get("/api/pointer/ptr_01J0000000000000000000000/resolve", headers=ID)
    assert r.status_code == 200
    body = r.json()
    assert body["locator"]["url"].startswith("https://")
    assert body["job_id"]
    assert "excerpt" not in body or body["excerpt"] is None  # text arrives later via the job (NFR-10)


@mark(f"{D2} §2 Pointer anatomy: key + locator + optional anchor + pin(sha256, extractor@version, retrieved_at)")
def test_pointer_anatomy():
    Pointer = need("pointers", "Pointer")
    p = Pointer(key="EFTA00326497", locator={"page_from": 4, "page_to": 5},
                pin={"sha256": "0" * 64, "extractor": "corroborate-pdftext@1.2.0", "retrieved_at": "2026-12-18T00:00:00Z"})
    assert p.anchor is None
    with pytest.raises(ValueError):
        Pointer(key="EFTA00326497", locator={"page_from": 4}, pin=None)
    with pytest.raises(ValueError):
        Pointer(key="", locator={"page_from": 4}, pin={"sha256": "0" * 64})


@mark(f"{D2} §4 Adapters: stable keys are validated per adapter (doj EFTA id, courtlistener, edgar, wayback)")
@pytest.mark.parametrize("adapter,good,bad", [
    ("doj", "EFTA00326497", "efta-1"),
    ("courtlistener", "cl:docket/4355835/entry/1320", "cl:docket/x"),
    ("edgar", "edgar:0000950170-24-012345", "edgar:123"),
    ("wayback", "wb:20240101000000/https://example.com/a", "wb:2024/https://example.com"),
])
def test_stable_key_per_adapter(adapter, good, bad):
    parse_key = need("pointers", "parse_key")
    assert parse_key(adapter, good)
    with pytest.raises(ValueError):
        parse_key(adapter, bad)


@mark(f"{D2} §3 Option C: hashed shingles, no source text in the anchor, re-findable after text shifts")
def test_quote_hash_anchor_roundtrip_and_no_text():
    make_anchor, locate = need("pointers", "make_quote_hash_anchor", "locate_anchor")
    text = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu"
    anchor = make_anchor(text, start=text.index("gamma"), end=text.index("zeta"))
    blob = repr(anchor)
    for word in ("gamma", "delta", "epsilon"):
        assert word not in blob
    shifted = "PREFACE ADDED. " + text
    span = locate(anchor, shifted)
    assert span is not None and shifted[span[0]:span[1]].startswith("gamma")
    assert locate(anchor, "completely different text about nothing at all, honestly") is None


@mark(f"{D2} §3 Option A fallback: scan-only page without text yields page-level anchor, never a fabricated span")
def test_empty_extraction_falls_back_to_page_level():
    anchor_for = need("pointers", "anchor_for")
    a = anchor_for(extracted_text="", page_from=7, page_to=7)
    assert a.kind == "none"


@pytest.mark.parametrize("old,new,expected", [
    ({"sha256": "a", "url": "u1"}, {"status": 200, "sha256": "a", "url": "u2", "anchor_found": True}, "moved"),
    ({"sha256": "a", "url": "u"}, {"status": 200, "sha256": "b", "url": "u", "anchor_found": True}, "changed"),
    ({"sha256": "a", "url": "u"}, {"status": 200, "sha256": "b", "url": "u", "anchor_found": False}, "broken"),
    ({"sha256": "a", "url": "u"}, {"status": 404, "consecutive_gone": 2, "sha256": None, "url": "u", "anchor_found": False}, "broken"),
    ({"sha256": "a", "url": "u"}, {"status": 410, "consecutive_gone": 2, "sha256": None, "url": "u", "anchor_found": False}, "broken"),
    ({"sha256": "a", "url": "u"}, {"status": 200, "sha256": "a", "url": "u", "anchor_found": True}, "ok"),
])
@mark(f"{D2} §6 Change detection (FR-8): moved / changed / broken classification")
def test_change_detection(old, new, expected):
    classify = need("pointers", "classify_recheck")
    assert classify(old, new) == expected


@mark(f"{D2} §6 + ADR-0003: withdrawn source content is never restored, no cached copy served")
def test_withdrawn_is_never_restored():
    resolve_view = need("pointers", "resolve_view")
    v = resolve_view(pointer_status="withdrawn", withdrawn_on="2026-02-20", cached_excerpt="old text from before withdrawal")
    assert v["excerpt"] is None
    assert v["banner"] == "withdrawn by source on 2026-02-20"


@mark(f"{D2} §5.5 Resolution: only the verification outcome is written durably")
def test_only_verification_outcome_persisted():
    resolve_and_record = need("pointers", "resolve_and_record")
    writes = []

    class Adapter:
        def fetch_text(self, key):
            return "SOURCE TEXT THAT MUST NOT BE STORED"

    resolve_and_record(pointer_id="ptr_1", adapter=Adapter(), anchor=None, durable_write=lambda row: writes.append(row))
    assert writes and set(writes[0]) <= {"id", "last_verified_at", "last_verify_result"}
    assert "SOURCE TEXT" not in repr(writes)


# ---- catalog gate (ADR-0007, design 03 §7) ------------------------------------------------------
@mark("docs/adr/0007-evidence-catalog.md: citation is gated by catalog review_state == approved")
@pytest.mark.parametrize("state", ["proposed", "changes_requested", "rejected"])
def test_cannot_cite_unapproved_item(state):
    create_statement = need("catalog", "create_statement")
    with pytest.raises(PermissionError):
        create_statement(item={"id": "evi_1", "review_state": state}, paraphrase="The 302 states that X.")


@mark("docs/design/03-contribution-and-review.md §7 Catalog review: rejecting an approved source/item marks every dependant broken and queues re-review")
def test_after_the_fact_rejection_cascades():
    reject_item = need("catalog", "reject_item")
    graph = {"statements": {"stm_1": "evi_1"}, "events": {"evt_1": ["stm_1"]}, "relationships": {}, "inferences": {"evt_9": ["evt_1"]}}
    result = reject_item("evi_1", graph, reason="not a primary source")
    assert result.broken == {"stm_1", "evt_1", "evt_9"}
    assert result.rereview_queue_scopes
