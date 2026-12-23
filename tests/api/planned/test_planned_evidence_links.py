"""ADR-0014 (trusted-source content only) + docs/design/02 §6-§7, 03 §11, 04 §3.9.

Proposed seams: app.sources, app.content, app.changes, app.linkcheck, app.links, app.catalog, app.flags.
No test makes a network request: resolvers and transports are passed in.
"""
import hashlib

import pytest
from planned_helpers import ID, mark, need
from starlette.testclient import TestClient

ADR = "docs/adr/0014-trusted-source-content.md"
D2 = "docs/design/02-evidence-pointers.md"
D3 = "docs/design/03-contribution-and-review.md"
D4 = "docs/design/04-security-and-threat-model.md"

PUBLIC = "93.184.216.34"
DOJ = "https://www.justice.gov/epstein/files/DataSet%201/EFTA00000001.pdf"
OTHER = "https://news.example.com/story"
WRITE = {**ID, "X-Requested-With": "corroborate", "Origin": "http://corroborate.test"}


def public(_host):
    return [PUBLIC]


class Recorder:
    """Transport double. `replies` maps URL to (status, headers); every call and every body read is recorded."""

    def __init__(self, replies=None, default=(200, {})):
        self.replies, self.default, self.calls, self.body_reads = replies or {}, default, [], 0

    def __call__(self, method, url, *, address, headers):
        self.calls.append((method, url, address, dict(headers)))
        status, resp_headers = self.replies.get((method, url), self.replies.get(url, self.default))
        recorder = self

        class Response:
            status_code = status
            headers = resp_headers

            def read(self):
                recorder.body_reads += 1
                return b"body"

        return Response()


# ---- trusted-source list --------------------------------------------------------------------------
@mark(f"{D4} §3.9 Trusted-source list: https hosts whose final label is exactly gov")
@pytest.mark.parametrize("url", [DOJ, "https://www.sec.gov/Archives/x.txt", "https://dos.ny.gov/x", "https://WWW.JUSTICE.GOV/epstein"])
def test_gov_hosts_are_trusted(url):
    is_trusted = need("sources", "is_trusted")
    assert is_trusted(url) is True


@mark(f"{D4} §3.9 Trusted-source list: look-alike suffix, userinfo, trailing dot, IDN, IP and http forms do not match")
@pytest.mark.parametrize("url", [
    "https://justice.gov.example.com/x", "https://www.gov.uk/x", "https://examplegov.com/x", "https://example.com/?u=.gov",
    "https://justice.gov@example.com/x", "https://user@www.justice.gov/x", "https://www.justice.gov./x",
    "https://www.justіce.gov/x", "https://xn--justce-7fg.gov/x", "https://93.184.216.34/x", "https://gov/x",
    "http://www.justice.gov/x", "https://example.com/x",
])
def test_untrusted_and_lookalike_hosts_do_not_match(url):
    is_trusted = need("sources", "is_trusted")
    assert is_trusted(url) is False


@mark(f"{ADR}: a host outside .gov is trusted only when the list names it exactly (CourtListener is not listed by default)")
def test_named_hosts_are_exact_and_none_by_default():
    is_trusted = need("sources", "is_trusted")
    url = "https://www.courtlistener.com/docket/1/"
    assert is_trusted(url) is False
    assert is_trusted(url, named_hosts={"www.courtlistener.com"}) is True
    assert is_trusted("https://api.www.courtlistener.com/x", named_hosts={"www.courtlistener.com"}) is False


@mark(f"{ADR}: content of a URL outside the trusted list is never requested")
def test_unlisted_url_content_is_never_requested():
    fetch_content = need("content", "fetch_content")
    t = Recorder()
    with pytest.raises(PermissionError):
        fetch_content(OTHER, transport=t, resolver=public)
    assert t.calls == []


@mark(f"{D4} §3.9 Trusted-source list: every redirect hop must be listed, so a redirect cannot leave the tier")
def test_redirect_off_the_trusted_list_is_refused():
    fetch_content = need("content", "fetch_content")
    t = Recorder({DOJ: (302, {"location": OTHER})})
    with pytest.raises(PermissionError):
        fetch_content(DOJ, transport=t, resolver=public)
    assert [c[1] for c in t.calls] == [DOJ]


@mark(f"{D4} §3.9: a listed host that resolves to a non-public address is refused")
def test_trusted_host_resolving_to_private_address_is_refused():
    fetch_content = need("content", "fetch_content")
    t = Recorder()
    with pytest.raises(PermissionError):
        fetch_content(DOJ, transport=t, resolver=lambda h: ["10.0.0.5"])
    assert t.calls == []


@mark(f"{D4} §3.9: extracted content is returned as plain text, never HTML")
def test_extracted_page_text_is_plain():
    extract_text = need("content", "extract_text")
    text = extract_text(b"<html><body><script>alert(1)</script><p>Visible <b>words</b></p></body></html>", "text/html")
    assert "Visible words" in text
    assert "<" not in text and "alert" not in text


@mark(f"{D4} §3.9: extraction enforces a size cap")
def test_oversized_source_is_refused():
    extract_text, max_bytes = need("content", "extract_text", "MAX_BYTES")
    with pytest.raises(ValueError):
        extract_text(b"x" * (max_bytes + 1), "text/plain")


# ---- change detection ------------------------------------------------------------------------------
PASSAGES = ["The first passage about an unrelated matter.", "The cited passage naming a date."]


@mark(f"{D2} §6: files are pinned by the sha256 of their bytes, with a hash per passage and no source text")
def test_file_pin_hashes_bytes_and_stores_no_text():
    make_pin = need("changes", "make_pin")
    data = b"%PDF-1.4 sample"
    pin = make_pin(kind="file", data=data, passages=PASSAGES, extractor="x@1")
    assert pin["sha256"] == hashlib.sha256(data).hexdigest()
    assert len(pin["passage_hashes"]) == 2 and pin["extractor"] == "x@1"
    assert "cited passage" not in repr(pin)


@mark(f"{D2} §6: a page is pinned on its normalised main text, so changes outside it do not register")
def test_page_pin_ignores_markup_and_whitespace_noise():
    make_pin = need("changes", "make_pin")
    a = make_pin(kind="page", data=b"<nav>1</nav><main><p>Same  words</p></main>", extractor="x@1")
    b = make_pin(kind="page", data=b"<nav>2</nav><main>\n<p>Same words</p>\n</main>", extractor="x@1")
    assert a["sha256"] == b["sha256"]


@mark(f"{D2} §6: an unchanged cited passage keeps the item approved; a changed or missing one requires re-validation")
@pytest.mark.parametrize("new_passages,state,excerpt_visible", [
    (PASSAGES, "approved", True),
    (["A rewritten first passage.", PASSAGES[1]], "approved", True),
    ([PASSAGES[0], "The cited passage naming another date."], "awaiting_revalidation", False),
    ([PASSAGES[0]], "awaiting_revalidation", False),
])
def test_change_to_cited_passage_requires_revalidation(new_passages, state, excerpt_visible):
    make_pin, recheck = need("changes", "make_pin", "recheck")
    approved = make_pin(kind="page", passages=PASSAGES, extractor="x@1")
    result = recheck(approved, cited=1, fetched=make_pin(kind="page", passages=new_passages, extractor="x@1"))
    assert (result.state, result.excerpt_visible) == (state, excerpt_visible)


@mark(f"{D2} §6: a changed cited passage is never re-pinned automatically")
def test_changed_cited_passage_is_not_repinned():
    make_pin, recheck = need("changes", "make_pin", "recheck")
    approved = make_pin(kind="page", passages=PASSAGES, extractor="x@1")
    result = recheck(approved, cited=1, fetched=make_pin(kind="page", passages=["x", "y"], extractor="x@1"))
    assert result.new_approved_pin is None


@mark(f"{D2} §6: a failed fetch is not a change; the status is kept and no excerpt is shown")
@pytest.mark.parametrize("failure", [403, 429, 500, 503, "timeout", "tls"])
def test_fetch_failure_keeps_status_without_excerpt(failure):
    recheck_failed = need("changes", "recheck_failed")
    result = recheck_failed(state="approved", failure=failure)
    assert (result.state, result.excerpt_visible) == ("approved", False)


@mark(f"{D2} §6 Host pause: several changes on one host in a short window pause its live content and alert moderators")
def test_burst_of_changes_pauses_host():
    HostMonitor = need("changes", "HostMonitor")
    alerts, now = [], [0.0]
    m = HostMonitor(threshold=3, window_seconds=3600, clock=lambda: now[0], alert=alerts.append)
    for item in ("a", "b"):
        m.record_change("www.justice.gov", item)
    assert m.paused("www.justice.gov") is False and alerts == []
    m.record_change("www.justice.gov", "c")
    assert m.paused("www.justice.gov") is True and len(alerts) == 1
    assert m.paused("www.sec.gov") is False


@mark(f"{D2} §6 Host pause: a TLS failure or a redirect to another host pauses the host")
@pytest.mark.parametrize("signal", ["tls_failure", "offsite_redirect"])
def test_host_signals_pause_live_content(signal):
    HostMonitor = need("changes", "HostMonitor")
    m = HostMonitor(threshold=3, window_seconds=3600, clock=lambda: 0.0, alert=lambda *_: None)
    m.record_signal("www.justice.gov", signal)
    assert m.paused("www.justice.gov") is True


@mark(f"{D3} §7: approval pins the exact version the reviewer confirmed")
def test_approval_requires_the_confirmed_version():
    approve = need("catalog", "approve_item")
    item = {"id": "evi_1", "review_state": "proposed", "url": DOJ, "current_version": "evv_2"}
    with pytest.raises(ValueError):
        approve(item, reviewer="acct_r", confirmed_version="evv_1")
    assert approve(item, reviewer="acct_r", confirmed_version="evv_2")["approved_version"] == "evv_2"


# ---- liveness check: address guard ----------------------------------------------------------------
@mark(f"{D4} §3.9 Liveness check: non-public IPv4, IPv6 and mapped addresses are refused")
@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1",
    "240.0.0.1", "::1", "::", "fe80::1", "fc00::1", "ff02::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1",
])
def test_non_public_addresses_refused(address):
    check_destination = need("linkcheck", "check_destination")
    with pytest.raises(PermissionError):
        check_destination("http://name.example/x", resolver=lambda h: [address])


@mark(f"{D4} §3.9: one non-public answer among several refuses the name")
def test_mixed_answers_refused():
    check_destination = need("linkcheck", "check_destination")
    with pytest.raises(PermissionError):
        check_destination("http://name.example/x", resolver=lambda h: [PUBLIC, "10.1.2.3"])


@mark(f"{D4} §3.9: only http and https on ports 80 and 443")
@pytest.mark.parametrize("url", ["http://name.example:8080/", "https://name.example:22/", "gopher://name.example/"])
def test_other_ports_and_schemes_refused(url):
    check_destination = need("linkcheck", "check_destination")
    with pytest.raises(PermissionError):
        check_destination(url, resolver=public)


@mark(f"{D4} §3.9: the connection uses the address that was checked; a second lookup cannot change it")
def test_connects_to_the_checked_address():
    check_link = need("linkcheck", "check_link")
    answers = iter([[PUBLIC], ["127.0.0.1"]])
    t = Recorder()
    check_link(OTHER, transport=t, resolver=lambda h: next(answers))
    assert [c[2] for c in t.calls] == [PUBLIC]


@mark(f"{D4} §3.9: each redirect is checked again")
def test_redirect_to_private_address_is_not_followed():
    check_link = need("linkcheck", "check_link")
    target = "http://inner.example/"
    t = Recorder({OTHER: (302, {"location": target})})
    result = check_link(OTHER, transport=t, resolver=lambda h: ["10.0.0.1"] if h == "inner.example" else [PUBLIC])
    assert result == "unknown"
    assert target not in [c[1] for c in t.calls]


@mark(f"{D4} §3.9: at most three redirects are followed")
def test_redirect_limit():
    check_link = need("linkcheck", "check_link")
    urls = [f"https://r.example/{i}" for i in range(6)]
    t = Recorder({a: (302, {"location": b}) for a, b in zip(urls, urls[1:])})
    assert check_link(urls[0], transport=t, resolver=public) == "unknown"
    assert len(t.calls) == 4


@mark(f"{D4} §3.9: HEAD first, GET as a fallback, and the response body is never read")
def test_head_then_get_without_reading_the_body():
    check_link = need("linkcheck", "check_link")
    t = Recorder({("HEAD", OTHER): (405, {}), ("GET", OTHER): (200, {})})
    assert check_link(OTHER, transport=t, resolver=public) == "alive"
    assert [c[0] for c in t.calls] == ["HEAD", "GET"]
    assert t.body_reads == 0


@mark(f"{D4} §3.9: no cookies or credentials are sent")
def test_no_cookies_or_credentials_sent():
    check_link = need("linkcheck", "check_link")
    t = Recorder({"https://a.example/": (302, {"location": "https://b.example/", "set-cookie": "s=1"})})
    check_link("https://a.example/", transport=t, resolver=public)
    assert len(t.calls) == 2
    for *_, headers in t.calls:
        assert not {"cookie", "authorization", "proxy-authorization"} & {k.lower() for k in headers}


@mark(f"{D4} §3.9: short timeouts")
def test_timeouts_are_short():
    timeout = need("linkcheck", "TIMEOUT_SECONDS")
    assert 0 < timeout <= 10


@mark(f"{D4} §3.9: rate limits per domain and per account")
@pytest.mark.parametrize("vary", ["account", "domain"])
def test_link_check_rate_limits(vary):
    Limiter = need("linkcheck", "RateLimiter")
    lim = Limiter(per_domain=3, per_account=3, window_seconds=60, clock=lambda: 0.0)

    def key(i):
        return {"domain": "a.example" if vary == "account" else f"d{i}.example",
                "account": f"acct_{i}" if vary == "account" else "acct_1"}

    # "account": many accounts on one domain hit the domain limit; "domain": one account on many domains hits its own.
    assert [lim.allow(**key(i)) for i in range(4)] == [True, True, True, False]


@mark(f"{D2} §6: refusals, server errors, timeouts and a single 404 are unknown, never dead")
@pytest.mark.parametrize("history", [[403], [429], [500], [503], ["timeout"], [404], [410], [403, 403, 403], [404, 200], [404, 503]])
def test_ambiguous_results_are_unknown_or_alive(history):
    classify = need("linkcheck", "classify")
    assert classify(history) == ("alive" if history[-1] == 200 else "unknown")


@mark(f"{D2} §6: only repeated 404 or 410 is dead")
@pytest.mark.parametrize("history", [[404, 404], [410, 410], [404, 410]])
def test_repeated_gone_is_dead(history):
    classify = need("linkcheck", "classify")
    assert classify(history) == "dead"


@mark(f"{D2} §6: the submitter sees only alive, dead or unknown, with no status text, timing or headers")
def test_submitter_view_is_reduced():
    public_result = need("linkcheck", "public_result")
    record = {"result": "unknown", "status": 500, "elapsed": 1.2, "headers": {"server": "x"}, "address": PUBLIC}
    assert public_result(record) == {"result": "unknown"}


@mark(f"{D2} §6: a dead link warns reviewers and never rejects or removes the item")
def test_dead_link_only_warns():
    apply_link_result = need("catalog", "apply_link_result")
    item = {"id": "evi_1", "review_state": "approved", "retired_at": None}
    out = apply_link_result(item, "dead")
    assert (out["review_state"], out["retired_at"]) == ("approved", None)
    assert out["warnings"] == ["dead_link"]


# ---- link rules -----------------------------------------------------------------------------------
@mark(f"{D2} §6 Link rules: rel attributes and a visible domain")
def test_rendered_link_attributes():
    render_link = need("links", "render_link")
    link = render_link(OTHER)
    assert set(link["rel"].split()) == {"nofollow", "ugc", "noopener", "noreferrer"}
    assert link["domain"] == "news.example.com" and link["href"] == OTHER


@mark(f"{D2} §6 Link rules: a blocked domain cannot be proposed and is not rendered as a link")
def test_blocked_domain():
    validate_url, render_link = need("links", "validate_url", "render_link")
    blocked = {"bad.example"}
    for url in ("https://bad.example/x", "https://sub.bad.example/x"):
        with pytest.raises(ValueError):
            validate_url(url, blocklist=blocked)
        assert render_link(url, blocklist=blocked)["href"] is None
    assert validate_url("https://notbad.example/x", blocklist=blocked)


@mark(f"{D2} §6 Link rules: an internationalised domain shows its Punycode form and a warning")
def test_lookalike_domain_warning():
    render_link = need("links", "render_link")
    link = render_link("https://exаmple.com/x")  # Cyrillic а
    assert link["domain"].startswith("xn--") and link["warning"] == "lookalike_domain"


@mark(f"{D2} §7: readers are offered a save-to-Wayback link that their own browser opens")
def test_save_to_wayback_is_a_link_only():
    save_link = need("links", "wayback_save_link")
    assert save_link(OTHER) == f"https://web.archive.org/save/{OTHER}"


@mark(f"{D2} §7: proposing an unlisted URL reads nothing and requests no archive copy")
def test_proposal_of_unlisted_url_makes_no_content_or_archive_request():
    propose = need("catalog", "propose_item")
    t = Recorder()
    item = propose(OTHER, description="d", tags=[], transport=t, resolver=public)
    assert item["review_state"] == "proposed"
    assert item["content_sha256"] is None and item["capture_ref"] is None
    assert t.body_reads == 0
    assert all(c[1] == OTHER for c in t.calls)  # at most the liveness check; nothing to archive.org


# ---- flags ----------------------------------------------------------------------------------------
def _item(author="acct_author"):
    return {"id": "evi_1", "review_state": "approved", "created_by": author}


@mark(f"{D3} §11 Flags: route POST /api/catalog/items/{{id}}/flags requires an identity")
def test_flag_route_requires_identity():
    from app.main import app
    c = TestClient(app, base_url="http://corroborate.test")
    headers = {k: v for k, v in WRITE.items() if k not in ID}
    r = c.post("/api/catalog/items/evi_1/flags", json={"reason": "dead"}, headers=headers)
    assert r.status_code == 401


@mark(f"{D3} §11 Flags: any account can flag an approved item with a listed reason")
@pytest.mark.parametrize("reason", ["unsupported_claim", "dead", "malicious", "other"])
def test_flag_reason_codes(reason):
    FlagBook = need("flags", "FlagBook")
    assert FlagBook(threshold=3).flag(_item(), by="acct_1", reason=reason).state == "open"


@mark(f"{D3} §11 Flags: an unknown reason and a flag on an unapproved item are refused")
def test_flag_refusals():
    FlagBook = need("flags", "FlagBook")
    book = FlagBook(threshold=3)
    with pytest.raises(ValueError):
        book.flag(_item(), by="acct_1", reason="because")
    with pytest.raises(ValueError):
        book.flag({**_item(), "review_state": "proposed"}, by="acct_1", reason="dead")


@mark(f"{D3} §11 Flags: per-account limits, including one open flag per account per item")
def test_flag_limits_per_account():
    FlagBook = need("flags", "FlagBook")
    book = FlagBook(threshold=3, per_account_limit=2)
    book.flag(_item(), by="acct_1", reason="dead")
    with pytest.raises(PermissionError):
        book.flag(_item(), by="acct_1", reason="malicious")
    book.flag({**_item(), "id": "evi_2"}, by="acct_1", reason="dead")
    with pytest.raises(PermissionError):
        book.flag({**_item(), "id": "evi_3"}, by="acct_1", reason="dead")


@mark(f"{D3} §11 Flags: a threshold of distinct accounts returns the item to review without rejecting it")
def test_flag_threshold_queues_rereview():
    FlagBook = need("flags", "FlagBook")
    book, item = FlagBook(threshold=3), _item()
    for who in ("acct_1", "acct_2"):
        book.flag(item, by=who, reason="unsupported_claim")
    assert book.under_rereview("evi_1") is False
    book.flag(item, by="acct_3", reason="unsupported_claim")
    assert book.under_rereview("evi_1") is True
    assert item["review_state"] == "approved"


@mark(f"{D3} §11 Flags: neither the flagger nor the item's author can resolve a flag")
@pytest.mark.parametrize("resolver_id", ["acct_1", "acct_author"])
def test_flag_cannot_be_resolved_by_flagger_or_author(resolver_id):
    FlagBook = need("flags", "FlagBook")
    book = FlagBook(threshold=3)
    f = book.flag(_item(), by="acct_1", reason="dead")
    with pytest.raises(PermissionError):
        book.resolve(f.id, by=resolver_id, is_reviewer=True, outcome="dismissed", note="n")


@mark(f"{D3} §11 Flags: a reviewer resolves a flag with a reason; other accounts cannot")
def test_flag_resolution_requires_reviewer_and_reason():
    FlagBook = need("flags", "FlagBook")
    book = FlagBook(threshold=3)
    f = book.flag(_item(), by="acct_1", reason="dead")
    with pytest.raises(PermissionError):
        book.resolve(f.id, by="acct_2", is_reviewer=False, outcome="dismissed", note="n")
    with pytest.raises(ValueError):
        book.resolve(f.id, by="acct_r", is_reviewer=True, outcome="dismissed", note="")
    assert book.resolve(f.id, by="acct_r", is_reviewer=True, outcome="upheld", note="n").state == "upheld"
