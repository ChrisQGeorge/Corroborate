"""ADR-0004 + docs/design/03-contribution-and-review.md. Proposed seam: app.changes."""
import pytest
from planned_helpers import mark, need

D3 = "docs/design/03-contribution-and-review.md"

LEGAL = [  # (from, event, to) exactly as the §3 diagram
    ("draft", "submit", "submitted"),
    ("submitted", "validation_failed", "draft"),
    ("submitted", "request_changes", "changes_requested"),
    ("changes_requested", "push", "submitted"),
    ("submitted", "approve", "approved"),
    ("approved", "merge", "merged"),
    ("submitted", "close", "closed"),
    ("approved", "main_moved_conflict", "draft"),
]


@pytest.mark.parametrize("src,event,dst", LEGAL)
@mark(f"{D3} §3 CR state machine")
def test_legal_transitions(src, event, dst):
    transition = need("changes", "transition")
    assert transition(src, event) == dst


@mark(f"{D3} §3 CR state machine (merged/closed are terminal)")
@pytest.mark.parametrize("terminal", ["merged", "closed"])
def test_terminal_states_have_no_exits(terminal):
    transition, IllegalTransition = need("changes", "transition", "IllegalTransition")
    for ev in ("submit", "approve", "merge", "push", "close", "request_changes"):
        with pytest.raises(IllegalTransition):
            transition(terminal, ev)


@mark(f"{D3} §3: there is no force merge; moderators can only close")
def test_no_force_merge_event():
    transition, IllegalTransition = need("changes", "transition", "IllegalTransition")
    for state in ("draft", "submitted", "changes_requested", "approved"):
        with pytest.raises(IllegalTransition):
            transition(state, "force_merge")


@mark(f"{D3} §3: close needs a reason")
def test_close_requires_reason():
    close = need("changes", "close")
    with pytest.raises(ValueError):
        close(cr_state="submitted", actor="alice", reason="")


@mark(f"{D3} §3: a new push after approval resets approvals (stale-review dismissal)")
def test_push_after_approval_dismisses_approvals():
    ChangeRequest = need("changes", "ChangeRequest")
    cr = ChangeRequest(author="alice", touches=["entity:ent_1"])
    cr.submit()
    cr.approve("bob")
    assert cr.approvals == {"bob"}
    cr.push(new_head="abc123")
    assert cr.approvals == set()
    assert cr.state == "submitted"


@mark(f"{D3} §3: authors cannot approve their own CR")
def test_author_cannot_approve():
    ChangeRequest, NotEligible = need("changes", "ChangeRequest", "NotEligible")
    cr = ChangeRequest(author="alice", touches=["entity:ent_1"])
    cr.submit()
    with pytest.raises(NotEligible):
        cr.approve("alice")


@mark(f"{D3} §3: reviewers who co-authored commits in the CR cannot approve it")
def test_coauthor_cannot_approve():
    ChangeRequest, NotEligible = need("changes", "ChangeRequest", "NotEligible")
    cr = ChangeRequest(author="alice", touches=["entity:ent_1"], commit_authors={"alice", "carol"})
    cr.submit()
    with pytest.raises(NotEligible):
        cr.approve("carol")


@mark(f"{D3} §5: approval needed from >=1 eligible reviewer of EACH touched owned scope")
def test_quorum_requires_every_touched_scope():
    quorum_met = need("changes", "quorum_met")
    scopes = {"entity:a": {"owner": "grpA", "n": 1}, "entity:b": {"owner": "grpB", "n": 1}}
    eligible = {"entity:a": {"bob"}, "entity:b": {"dave"}}
    assert quorum_met(scopes, approvals={"bob"}, eligible=eligible) is False
    assert quorum_met(scopes, approvals={"bob", "dave"}, eligible=eligible) is True


@mark(f"{D3} §5: ownerless scopes fall back to the general graph-reviewer pool")
def test_ownerless_scope_uses_general_pool():
    quorum_met = need("changes", "quorum_met")
    scopes = {"entity:a": {"owner": None, "n": 1}}
    assert quorum_met(scopes, approvals={"gina"}, eligible={"entity:a": {"gina"}}) is True


@mark(f"{D3} §5: N is 2 for high_traffic or recently locked scopes (default 1)")
def test_required_approvals_per_scope():
    required_approvals = need("changes", "required_approvals")
    assert required_approvals({"high_traffic": False, "recently_locked": False}) == 1
    assert required_approvals({"high_traffic": True, "recently_locked": False}) == 2
    assert required_approvals({"high_traffic": False, "recently_locked": True}) == 2


@mark("docs/adr/0004-peer-reviewed-change-requests.md: inferences are reviewed to the same bar as evidence")
def test_inference_same_approval_bar_as_evidence():
    required_approvals = need("changes", "required_approvals")
    base = {"high_traffic": False, "recently_locked": False}
    assert required_approvals({**base, "kind": "inference"}) == required_approvals({**base, "kind": "evidence"})


@mark(f"{D3} §8 Locks: locked scopes refuse CRs from non-moderators; open CRs touching them freeze")
def test_lock_blocks_non_moderators_and_freezes_open_crs():
    can_open_cr, freeze_open_crs = need("changes", "can_open_cr", "freeze_open_crs")
    lock = {"scope": "entity:a", "reason": "edit war", "expires_at": "2099-01-01T00:00:00Z"}
    assert can_open_cr(user_roles={"contributor"}, scope="entity:a", locks=[lock]) is False
    assert can_open_cr(user_roles={"moderator"}, scope="entity:a", locks=[lock]) is True
    assert freeze_open_crs([{"id": "cr1", "touches": ["entity:a"]}], lock)[0]["frozen"] is True


@mark(f"{D3} §8 Locks: reason and expiry are required")
def test_lock_requires_reason_and_expiry():
    Lock = need("changes", "Lock")
    with pytest.raises(ValueError):
        Lock(scope="entity:a", by="mod", reason="", expires_at="2099-01-01T00:00:00Z")
    with pytest.raises(ValueError):
        Lock(scope="entity:a", by="mod", reason="x", expires_at=None)


@mark(f"{D3} §4.5 Validation: >200 changed rows needs a moderator acknowledgement (soft limit)")
def test_big_diff_needs_moderator_ack():
    validate_diff_size = need("validation", "validate_diff_size")
    assert validate_diff_size(changed_rows=200, acked_by_moderator=False).ok is True
    r = validate_diff_size(changed_rows=201, acked_by_moderator=False)
    assert r.ok is False and "moderator" in r.message.lower()
    assert validate_diff_size(changed_rows=5000, acked_by_moderator=True).ok is True


@mark(f"{D3} §4.4 Validation: the premise graph must be a DAG")
def test_premise_cycle_rejected():
    find_cycle = need("validation", "find_cycle")
    assert find_cycle([("evt_1", "evt_2"), ("evt_2", "evt_3")]) is None
    assert find_cycle([("evt_1", "evt_2"), ("evt_2", "evt_1")]) is not None
    assert find_cycle([("evt_1", "evt_1")]) is not None


@mark(f"{D3} §4.6 Validation: verdict-term lint is advisory (reviewer attention), never a block")
def test_verdict_terms_advise_not_block():
    lint_paraphrase = need("validation", "lint_paraphrase")
    r = lint_paraphrase("The 302 says he was guilty and trafficked minors")
    assert {f.term for f in r.flags} >= {"guilty", "trafficked"}
    assert r.blocking is False
