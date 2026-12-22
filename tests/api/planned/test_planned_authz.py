"""ADR-0011 + docs/design/05-authorization-model.md (+ 04 §3.4/§3.5). Proposed seam: app.authz."""
import pytest
from planned_helpers import mark, need

D5 = "docs/design/05-authorization-model.md"


class FakeFGA:
    def __init__(self, allow=(), boom=False):
        self.allow, self.boom, self.calls = set(allow), boom, []

    def check(self, user, relation, obj):
        self.calls.append((user, relation, obj))
        if self.boom:
            raise ConnectionError("openfga down")
        return (user, relation, obj) in self.allow


@mark("docs/design/04-security-and-threat-model.md §3.4: deny by default; every protected action calls OpenFGA Check")
def test_require_allows_only_on_explicit_check():
    require = need("authz", "require")
    fga = FakeFGA(allow={("user:alice", "can_review", "scope:entity:a")})
    assert require(fga, "user:alice", "can_review", "scope:entity:a") is True
    with pytest.raises(PermissionError):
        require(fga, "user:alice", "can_review", "scope:entity:b")
    assert len(fga.calls) == 2


@mark("docs/design/04-security-and-threat-model.md §3.4: deny by default, including when OpenFGA is unreachable (fail closed)")
def test_fails_closed_when_openfga_down():
    require = need("authz", "require")
    with pytest.raises(PermissionError):
        require(FakeFGA(boom=True), "user:alice", "moderator", "platform:main")


@mark(f"{D5} §1 note 1: lock rule is one explicit api rule: can_propose AND (not locked OR moderator)")
@pytest.mark.parametrize("can_propose,moderator,locked,expected", [
    (True, False, False, True),
    (True, False, True, False),
    (True, True, True, True),
    (False, False, False, False),
    (False, True, True, False),
])
def test_lock_semantics(can_propose, moderator, locked, expected):
    may_propose = need("authz", "may_propose")
    assert may_propose(can_propose=can_propose, is_moderator=moderator, locked=locked) is expected


@mark(f"{D5} §1 note 2: 'can review a CR' must hold for EVERY touched scope; merge rule computed in the api, author excluded")
def test_per_scope_merge_quorum_with_author_excluded():
    merge_ready = need("authz", "merge_ready")
    cr = {"author": "alice", "touches": {"scope:a": 1, "scope:b": 2}}
    can_review = {"scope:a": {"bob", "alice"}, "scope:b": {"bob", "carol", "alice"}}
    assert merge_ready(cr, approvals={"bob"}, can_review=can_review) is False       # scope:b needs 2
    assert merge_ready(cr, approvals={"bob", "carol"}, can_review=can_review) is True
    assert merge_ready(cr, approvals={"alice", "bob"}, can_review=can_review) is False  # alice is the author


@mark(f"{D5} §1: contributor is user:*, a `blocked` tuple removes can_contribute")
def test_blocked_user_cannot_contribute():
    can_contribute = need("authz", "can_contribute")
    assert can_contribute(tuples={("user:*", "contributor", "platform:main")}, user="user:alice") is True
    assert can_contribute(tuples={("user:*", "contributor", "platform:main"), ("user:alice", "blocked", "platform:main")}, user="user:alice") is False


@mark(f"{D5} §2 Tuple lifecycle: scope_owner rows mirror to scope#owner_group tuples, idempotently")
def test_scope_owner_sync_is_idempotent():
    sync_scope_owners = need("authz", "sync_scope_owners")
    rows = [{"object_kind": "entity", "object_id": "ent_1", "group_id": "grp_a"}]
    store: set = set()
    sync_scope_owners(rows, store)
    first = set(store)
    sync_scope_owners(rows, store)
    assert store == first == {("group:grp_a", "owner_group", "scope:entity:ent_1")}
    sync_scope_owners([], store)  # full reconcile removes tuples whose row is gone
    assert store == set()


@mark("docs/design/04-security-and-threat-model.md §3.5: OpenFGA url + preshared key are required outside dev (no defaults)")
@pytest.mark.parametrize("missing", ["OPENFGA_URL", "OPENFGA_API_KEY"])
def test_settings_require_openfga_outside_dev(monkeypatch, missing):
    from app.config import Settings
    for k in ("APP_ENV", "ALLOWED_HOSTS", "OPENFGA_URL", "OPENFGA_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("ALLOWED_HOSTS", "corroborate.example")
    for k, v in {"OPENFGA_URL": "http://openfga:8080", "OPENFGA_API_KEY": "k"}.items():
        if k != missing:
            monkeypatch.setenv(k, v)
    with pytest.raises(Exception) as e:
        Settings()
    assert missing in str(e.value)


@mark("docs/design/04-security-and-threat-model.md §3.5: Check query cache and iterator cache are OFF; BatchCheck is not used for decisions")
def test_client_never_enables_caches_or_batchcheck():
    client_options = need("authz", "client_options")
    o = client_options()
    assert o["check_query_cache"] is False and o["iterator_cache"] is False
    assert o["use_batch_check"] is False
