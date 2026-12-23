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


# ---- route level: object access and deny by default ---------------------------------------------------------------
# Proposed seams: app.authz.get_authz (dependency returning the client with `check`), app.changes.get_store
# (dependency) and app.changes.MemoryStore with add_change_request(id=, author=), add_fork(id=, maintainer=),
# snapshot().
D4 = "docs/design/04-security-and-threat-model.md"
ALICE, BOB, MOD = ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
                   "cccccccc-cccc-4ccc-8ccc-cccccccccccc")


def as_account(sub):
    return {"X-Auth-Request-User": sub}


def routes(monkeypatch, fga):
    """(client, store) for the app with the authorisation client and the store replaced."""
    get_authz = need("authz", "get_authz")
    get_store, MemoryStore = need("changes", "get_store", "MemoryStore")
    from fastapi.testclient import TestClient

    from app.main import app
    store = MemoryStore()
    store.add_change_request(id="cr_a", author=ALICE)
    store.add_change_request(id="cr_b", author=BOB)
    store.add_fork(id="fork_a", maintainer=ALICE)
    monkeypatch.setitem(app.dependency_overrides, get_authz, lambda: fga)
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)
    return TestClient(app, base_url="http://corroborate.test", raise_server_exceptions=False), store


def grants():
    return FakeFGA(allow={
        (f"user:{ALICE}", "can_edit", "change_request:cr_a"), (f"user:{ALICE}", "can_close", "change_request:cr_a"),
        (f"user:{MOD}", "can_close", "change_request:cr_a"), (f"user:{ALICE}", "can_edit", "fork:fork_a"),
    })


@mark(f"{D5} §1: change_request can_edit is the author; can_close is the author or a moderator")
def test_user_cannot_edit_or_close_another_users_change_request(monkeypatch):
    client, store = routes(monkeypatch, grants())
    url, before = "/api/change-requests/cr_a", store.snapshot()
    assert client.patch(url, json={"title": "t"}, headers=as_account(BOB)).status_code == 403
    assert client.post(f"{url}/close", json={"reason": "r"}, headers=as_account(BOB)).status_code == 403
    assert client.patch(url, json={"title": "t"}, headers=as_account(MOD)).status_code == 403
    assert store.snapshot() == before
    assert client.patch(url, json={"title": "t"}, headers=as_account(ALICE)).status_code == 200
    assert client.post(f"{url}/close", json={"reason": "r"}, headers=as_account(MOD)).status_code == 200


@mark(f"{D5} §1: fork can_edit is its maintainer")
def test_user_cannot_edit_another_maintainers_fork(monkeypatch):
    client, store = routes(monkeypatch, grants())
    before = store.snapshot()
    assert client.patch("/api/forks/fork_a", json={"title": "t"}, headers=as_account(BOB)).status_code == 403
    assert store.snapshot() == before
    assert client.patch("/api/forks/fork_a", json={"title": "t"}, headers=as_account(ALICE)).status_code == 200


@mark(f"{D4} §3.4: the check names the requested object; a relation on one object gives nothing on another")
def test_object_ids_are_checked_not_trusted(monkeypatch):
    fga = grants()
    client, store = routes(monkeypatch, fga)
    before = store.snapshot()
    other = client.patch("/api/change-requests/cr_b", json={"title": "t"}, headers=as_account(ALICE))
    missing = client.patch("/api/change-requests/cr_zz", json={"title": "t"}, headers=as_account(ALICE))
    assert other.status_code in (403, 404)
    assert (other.status_code, other.json()) == (missing.status_code, missing.json())
    assert (f"user:{ALICE}", "can_edit", "change_request:cr_b") in fga.calls
    assert store.snapshot() == before


@mark(f"{D4} §3.4: deny by default at the api layer: a changing route with no declared check is refused")
def test_new_mutating_route_without_check_is_denied():
    install_default_deny = need("authz", "install_default_deny")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app, done = FastAPI(), []

    @app.post("/api/new")
    def new():
        done.append(1)
        return {}

    install_default_deny(app)
    assert TestClient(app).post("/api/new", headers=as_account(ALICE)).status_code == 403
    assert done == []


@mark(f"{D4} §3.4: a route whose check cannot reach OpenFGA refuses and writes nothing")
def test_route_denies_when_openfga_unreachable(monkeypatch):
    client, store = routes(monkeypatch, FakeFGA(boom=True))
    before = store.snapshot()
    r = client.patch("/api/change-requests/cr_a", json={"title": "t"}, headers=as_account(ALICE))
    assert r.status_code in (403, 503)
    assert store.snapshot() == before


@mark(f"{D4} §3.5: decisions are not cached; a revoked relation takes effect on the next request")
def test_revoked_role_takes_effect_on_next_request(monkeypatch):
    fga = grants()
    client, _ = routes(monkeypatch, fga)
    url = "/api/change-requests/cr_a"
    assert client.patch(url, json={"title": "t"}, headers=as_account(ALICE)).status_code == 200
    fga.allow.discard((f"user:{ALICE}", "can_edit", "change_request:cr_a"))
    assert client.patch(url, json={"title": "u"}, headers=as_account(ALICE)).status_code == 403


@mark(f"{D5} §1: a `blocked` account cannot review, whatever reviewer role it also holds")
@pytest.mark.parametrize("has_role,blocked,expected", [(True, False, True), (True, True, False), (False, False, False)])
def test_blocked_reviewer_cannot_review(has_role, blocked, expected):
    may_review = need("authz", "may_review")
    assert may_review(has_reviewer_relation=has_role, is_blocked=blocked) is expected
