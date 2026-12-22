"""ADR-0003 (redaction is the publisher's job) + design 03 §4.6/§6/§10, 06 §6 takedown. Proposed seams: app.review, app.lint, app.takedown."""
import pytest
from planned_helpers import mark, module, need

ADR3 = "docs/adr/0003-redaction-is-the-publishers-job.md"


@mark(f"{ADR3}: human review + lints apply to USER-AUTHORED fields only, never to source documents")
def test_lint_scope_is_user_authored_fields_only():
    LINTED_FIELDS = need("lint", "LINTED_FIELDS")
    assert {"paraphrase", "description", "talk_post.body", "entity.summary", "relationship.rationale"} <= set(LINTED_FIELDS)
    assert not {"source_text", "excerpt", "evidence_item.title"} & set(LINTED_FIELDS)


@mark(f"{ADR3} + 01 §5 I7: there is no victim-name list and no machine screening of names; the PII lint flags patterns only")
def test_pii_lint_flags_patterns_not_names():
    lint_text = need("lint", "lint_text")
    r = lint_text("Call 212-555-0199 or mail jane@example.com, born 1970-01-02, lives at 12 Main Street")
    assert {f.kind for f in r.flags} >= {"phone", "email", "date_of_birth", "street_address"}
    r2 = lint_text("Jane Q. Public attended the dinner")  # names are NOT machine-screened (D3)
    assert r2.flags == []
    assert all(f.blocking is False for f in r.flags)


@mark("docs/design/03-contribution-and-review.md §6: the graph reviewer checklist has the five documented items")
def test_graph_review_checklist_items():
    checklist = need("review", "checklist")
    items = checklist("graph")
    assert len(items) == 5
    joined = " ".join(i.lower() for i in items)
    for needle in ("paraphrase", "stance", "precision", "premises", "neutral"):
        assert needle in joined


@mark("docs/design/03-contribution-and-review.md §6 + ADR-0003: approve is refused until every checklist item is ticked")
def test_approve_requires_complete_checklist():
    submit_review = need("review", "submit_review")
    items = need("review", "checklist")("graph")
    with pytest.raises(ValueError):
        submit_review(verdict="approve", checklist={i: True for i in items[:-1]} | {items[-1]: False}, body="")
    assert submit_review(verdict="approve", checklist={i: True for i in items}, body="ok").verdict == "approve"


@mark("docs/design/06-operations.md §6 takedown runbook step 3 + FR-41: main rewrite needs two distinct admins")
def test_takedown_needs_two_admins():
    takedown = need("takedown", "takedown")
    with pytest.raises(PermissionError):
        takedown(target="stm_1", approvers=["admin1"], reason_category="privacy")
    with pytest.raises(PermissionError):
        takedown(target="stm_1", approvers=["admin1", "admin1"], reason_category="privacy")
    entry = takedown(target="stm_1", approvers=["admin1", "admin2"], reason_category="privacy")
    assert entry["kind"] == "takedown" and entry["reason_category"] == "privacy"


@mark("docs/design/06-operations.md §5 + FR-41/NFR-7: every takedown is logged in the transparency log with a public reason category")
@pytest.mark.parametrize("bad", ["", "because", None])
def test_takedown_reason_category_is_controlled(bad):
    takedown = need("takedown", "takedown")
    with pytest.raises(ValueError):
        takedown(target="stm_1", approvers=["admin1", "admin2"], reason_category=bad)


@mark(f"{ADR3} + design 02 §6: pointers to items the source withdraws break by design (status broken, banner, no restore API)")
def test_withdrawn_pointer_breaks_dependants_and_has_no_restore():
    mark_withdrawn = need("pointers", "mark_withdrawn")
    r = mark_withdrawn("ptr_1", on="2026-02-20", dependants=["stm_1", "evt_1"])
    assert r.pointer_status == "broken" and r.dependants_status == {"stm_1": "broken", "evt_1": "broken"}
    assert not hasattr(module("pointers"), "restore_withdrawn")
