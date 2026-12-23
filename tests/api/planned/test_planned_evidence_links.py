"""ADR-0014 (trusted-source content only) + docs/design/02 §6-§7, 03 §11, 04 §3.9.

Proposed seams: app.sources, app.content, app.changes, app.outbound, app.linkcheck,
app.links,
app.catalog, app.flags.
No test makes a network request: resolvers and transports are passed in.
Functions that take a transport run in the fetching worker; the api has no outbound access.
"""
import ast
import hashlib
import importlib
from pathlib import Path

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
EDGAR = "https://www.sec.gov/Archives/edgar/data/320193/000095017024012345/doc.htm"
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
@pytest.mark.parametrize("url", [DOJ, "https://www.sec.gov/Archives/x.txt", "https://dos.ny.gov/x", "https://WWW.JUSTICE.GOV/epstein", EDGAR,
                                  "https://www.justice.gov:443/x"])
def test_gov_hosts_are_trusted(url):
    is_trusted = need("sources", "is_trusted")
    assert is_trusted(url) is True


@mark(f"{D4} §3.9 Trusted-source list: look-alike suffix, userinfo, trailing dot, IDN, IP and http forms do not match")
@pytest.mark.parametrize("url", [
    "https://justice.gov.example.com/x", "https://www.gov.uk/x", "https://examplegov.com/x", "https://example.com/?u=.gov",
    "https://justice.gov@example.com/x", "https://user@www.justice.gov/x", "https://www.justice.gov./x",
    "https://www.justіce.gov/x", "https://xn--justce-7fg.gov/x", "https://93.184.216.34/x", "https://gov/x",
    "http://www.justice.gov/x", "https://example.com/x",
    "https://example.com\\@www.justice.gov/x", "https://www.justice.gov\\.example.com/x", "https://example.com@www.justice.gov/x",
    "https://www.justice%2Egov/x", "https://www.justice\u3002gov/x", "https://www.justice.\uff47\uff4f\uff56/x",
    "https://www.justice.gov\t.example.com/x", "https://[::ffff:93.184.216.34]/x", "https://1572395042/x",
    "//www.justice.gov/x", "https://.gov/x", "https://example.com#@www.justice.gov",
])
def test_untrusted_and_lookalike_hosts_do_not_match(url):
    is_trusted = need("sources", "is_trusted")
    assert is_trusted(url) is False


@mark(f"{ADR}: CourtListener is listed; a host outside .gov is trusted only when the list names it exactly")
def test_named_hosts_are_exact():
    is_trusted = need("sources", "is_trusted")
    assert is_trusted("https://www.courtlistener.com/docket/1/") is True
    assert is_trusted("https://api.www.courtlistener.com/x") is False
    assert is_trusted("https://www.courtlistener.com.example.com/x") is False
    assert is_trusted("https://docs.example.org/x") is False
    assert is_trusted("https://docs.example.org/x", named_hosts={"docs.example.org"}) is True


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


@mark(f"{D4} §3.9 Trusted-source list: look-alike, plain-http and userinfo redirect targets are refused")
@pytest.mark.parametrize("target", [
    "https://www.justice.gov.example.com/x", "http://www.justice.gov/x", "https://www.justice.gov@example.com/x",
    "//news.example.com/x",
])
def test_redirect_bypass_targets_are_refused(target):
    fetch_content = need("content", "fetch_content")
    t = Recorder({DOJ: (302, {"location": target})})
    with pytest.raises(PermissionError):
        fetch_content(DOJ, transport=t, resolver=public)
    assert [c[1] for c in t.calls] == [DOJ]


@mark(f"{D4} §3.9 Trusted-source list: a later hop that leaves the list or resolves privately is refused")
@pytest.mark.parametrize("last,private_host", [(OTHER, None), (DOJ, "www.justice.gov")])
def test_second_redirect_hop_is_checked(last, private_host):
    fetch_content = need("content", "fetch_content")
    first = "https://a.example.gov/x"
    t = Recorder({first: (302, {"location": EDGAR}), EDGAR: (302, {"location": last})})
    with pytest.raises(PermissionError):
        fetch_content(first, transport=t, resolver=lambda h: ["10.0.0.5"] if h == private_host else [PUBLIC])
    assert [c[1] for c in t.calls] == [first, EDGAR]


@mark(f"{D4} §3.9 Trusted-source list: redirects that stay on the list are followed, relative ones included")
@pytest.mark.parametrize("location,target", [("/x.pdf", "https://www.justice.gov/x.pdf"), (EDGAR, EDGAR)])
def test_redirect_within_the_list_is_followed(location, target):
    fetch_content = need("content", "fetch_content")
    t = Recorder({DOJ: (302, {"location": location})})
    fetch_content(DOJ, transport=t, resolver=public)
    assert [c[1] for c in t.calls] == [DOJ, target]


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
    (["An inserted passage.", *PASSAGES], "approved", True),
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
@pytest.mark.parametrize("failure", [403, 404, 429, 500, 503, "timeout", "tls", "dns"])
def test_fetch_failure_keeps_status_without_excerpt(failure):
    recheck_failed = need("changes", "recheck_failed")
    result = recheck_failed(state="approved", failure=failure)
    assert (result.state, result.excerpt_visible) == ("approved", False)
    assert result.new_approved_pin is None


@mark(f"{D3} §7: approval pins the exact version the reviewer confirmed")
def test_approval_requires_the_confirmed_version():
    approve = need("catalog", "approve_item")
    item = {"id": "evi_1", "review_state": "proposed", "url": DOJ, "current_version": "evv_2"}
    with pytest.raises(ValueError):
        approve(item, reviewer="acct_r", confirmed_version="evv_1")
    assert approve(item, reviewer="acct_r", confirmed_version="evv_2")["approved_version"] == "evv_2"


@mark(f"{D2} §5: a change to the cited passage drops the cached excerpt at once, before the TTL ends")
def test_stale_excerpt_is_hidden_at_once():
    make_pin, recheck = need("changes", "make_pin", "recheck")
    ExcerptCache = need("content", "ExcerptCache")
    cache = ExcerptCache(ttl_seconds=86400, clock=lambda: 0.0)
    approved = make_pin(kind="page", passages=PASSAGES, extractor="x@1")
    fetched = make_pin(kind="page", passages=[PASSAGES[0], "Another date."], extractor="x@1")
    for pointer, cited in (("ptr_same", 0), ("ptr_changed", 1)):
        cache.put(pointer, PASSAGES[cited])
        cache.apply(pointer, recheck(approved, cited=cited, fetched=fetched))
    assert cache.get("ptr_changed") is None
    assert cache.get("ptr_same") == PASSAGES[0]


@mark(f"{D2} §6: a failed fetch drops the cached excerpt without changing the item's status")
def test_failed_fetch_hides_the_cached_excerpt():
    recheck_failed = need("changes", "recheck_failed")
    ExcerptCache = need("content", "ExcerptCache")
    cache = ExcerptCache(ttl_seconds=86400, clock=lambda: 0.0)
    cache.put("ptr_1", PASSAGES[1])
    cache.apply("ptr_1", recheck_failed(state="approved", failure=503))
    assert cache.get("ptr_1") is None


@mark(f"{D3} §7: a changed item is re-approved only by another reviewer confirming the new pinned version")
def test_reapproval_requires_the_new_pin():
    approve = need("catalog", "approve_item")
    item = {"id": "evi_1", "review_state": "approved", "awaiting_revalidation": True, "created_by": "acct_author",
            "url": DOJ, "approved_version": "evv_1", "current_version": "evv_2"}
    with pytest.raises(ValueError):
        approve(item, reviewer="acct_r", confirmed_version="evv_1")
    with pytest.raises(PermissionError):
        approve(item, reviewer="acct_author", confirmed_version="evv_2")
    out = approve(item, reviewer="acct_r", confirmed_version="evv_2")
    assert (out["approved_version"], out["awaiting_revalidation"]) == ("evv_2", False)


# ---- proposals on trusted hosts --------------------------------------------------------------------
@mark(f"{D2} §7: a proposal on a trusted host (EDGAR, other .gov) is fetched and pinned, with no copy kept")
@pytest.mark.parametrize("url", [EDGAR, "https://dos.ny.gov/record.pdf"])
def test_trusted_proposal_records_hash(url):
    propose = need("catalog", "propose_item")
    t = Recorder(default=(200, {"content-type": "application/pdf"}))
    item = propose(url, description="d", tags=[], transport=t, resolver=public)
    assert item["review_state"] == "proposed"
    assert item["content_sha256"] == hashlib.sha256(b"body").hexdigest()
    assert "stored_bytes" not in item and "blob" not in item
    assert {c[1] for c in t.calls} == {url}  # the archive request is a separate job


@mark(f"{D2} §6-§7: a failed fetch leaves a trusted-host proposal unpinned, with no copy kept")
def test_trusted_proposal_with_failed_fetch_is_not_pinned():
    propose = need("catalog", "propose_item")
    t = Recorder(default=(503, {}))
    item = propose(EDGAR, description="d", tags=[], transport=t, resolver=public)
    assert item["review_state"] == "proposed"
    assert item["content_sha256"] is None
    assert "stored_bytes" not in item and "blob" not in item


# ---- shared outbound request: address guard ----------------------------------------------------------------
@mark(f"{D4} §3.9 Address guard: non-public IPv4, IPv6 and mapped addresses are refused")
@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1",
    "240.0.0.1", "::1", "::", "fe80::1", "fc00::1", "ff02::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1",
])
def test_non_public_addresses_refused(address):
    check_destination = need("outbound", "check_destination")
    with pytest.raises(PermissionError):
        check_destination("http://name.example/x", resolver=lambda h: [address])


@mark(f"{D4} §3.9: one non-public answer among several refuses the name")
def test_mixed_answers_refused():
    check_destination = need("outbound", "check_destination")
    with pytest.raises(PermissionError):
        check_destination("http://name.example/x", resolver=lambda h: [PUBLIC, "10.1.2.3"])


@mark(f"{D4} §3.9: only http and https on ports 80 and 443")
@pytest.mark.parametrize("url", ["http://name.example:8080/", "https://name.example:22/", "gopher://name.example/"])
def test_other_ports_and_schemes_refused(url):
    check_destination = need("outbound", "check_destination")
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


# ---- one outbound path -----------------------------------------------------------------------------
NETWORK_MODULES = ("socket", "http.client", "urllib.request", "urllib3", "httpx", "requests", "aiohttp", "ftplib", "smtplib")


def _imported_names(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield from (f"{node.module}.{a.name}" for a in node.names)


@mark(f"{D4} §3.9 Outbound access: no code path outside the shared function makes outbound requests")
def test_only_the_shared_function_makes_outbound_requests():
    # A client for an internal service that needs one of these modules is added here by a reviewed edit.
    allowed = {"outbound.py"}
    outbound = importlib.import_module("app.outbound")
    root = Path(outbound.__file__).parent
    offenders = sorted(
        f"{path.relative_to(root)}: {name}"
        for path in root.rglob("*.py") if str(path.relative_to(root)) not in allowed
        for name in _imported_names(ast.parse(path.read_text()))
        if any(name == m or name.startswith(m + ".") for m in NETWORK_MODULES)
    )
    assert offenders == []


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


@mark(f"{D2} §7: proposing an unlisted URL reads nothing from it")
def test_proposal_of_unlisted_url_reads_no_content():
    propose = need("catalog", "propose_item")
    t = Recorder()
    item = propose(OTHER, description="d", tags=[], transport=t, resolver=public)
    assert item["review_state"] == "proposed"
    assert item["content_sha256"] is None and item["capture_ref"] is None
    assert t.body_reads == 0
    assert all(c[1] == OTHER for c in t.calls)  # at most the liveness check; the archive request is a separate job


# ---- archive copy on submit -----------------------------------------------------------------------
@mark(f"{D2} §7: submission queues the archive request and does not wait for it")
@pytest.mark.parametrize("url", [OTHER, EDGAR])
def test_submission_queues_archive_copy(url):
    propose = need("catalog", "propose_item")
    t, jobs = Recorder(), []
    item = propose(url, description="d", tags=[], transport=t, resolver=public, enqueue=jobs.append)
    assert [(j["kind"], j["url"]) for j in jobs if j["kind"] == "archive_copy"] == [("archive_copy", url)]
    assert not [c for c in t.calls if "web.archive.org" in c[1]]
    assert item["review_state"] == "proposed"


@mark(f"{D2} §7: a queue that is down never blocks a submission")
def test_archive_queue_failure_does_not_block_submission():
    propose = need("catalog", "propose_item")

    def broken(_job):
        raise ConnectionError("queue down")

    item = propose(OTHER, description="d", tags=[], transport=Recorder(), resolver=public, enqueue=broken)
    assert item["review_state"] == "proposed"


@mark(f"{D4} §3.9 Archive request: only the fixed archive host is contacted and only the archive URL is kept")
def test_archive_request_goes_to_the_fixed_host():
    request_copy = need("catalog", "request_archive_copy")
    path = f"/web/20261222000000/{OTHER}"
    t = Recorder(default=(302, {"location": path}))
    assert request_copy(OTHER, transport=t, resolver=public) == f"https://web.archive.org{path}"
    assert [c[1] for c in t.calls] == [f"https://web.archive.org/save/{OTHER}"]
    assert t.body_reads == 0


@mark(f"{D2} §7: a refused or failed archive request records nothing and raises nothing")
@pytest.mark.parametrize("failure", [403, 429, 500, TimeoutError, ConnectionError])
def test_failed_archive_request_is_ignored(failure):
    request_copy = need("catalog", "request_archive_copy")

    def transport(method, url, *, address, headers):
        if isinstance(failure, int):
            return Recorder(default=(failure, {}))(method, url, address=address, headers=headers)
        raise failure()

    assert request_copy(OTHER, transport=transport, resolver=public) is None


# ---- containment -----------------------------------------------------------------------------------
@mark(f"{D4} §3.9 Containment: the fetch worker is hardened like the other containers")
def test_fetch_worker_is_hardened():
    box = need("content", "SANDBOX")
    assert box["user"] not in ("root", "0", 0) and box["read_only_root"] is True
    assert box["cap_drop"] == ["ALL"] and box["secrets"] == []
    assert box["timeout_seconds"] > 0 and box["max_bytes"] > 0


@mark(f"{D2} §6: a file is hashed before it is parsed; a mismatch is never parsed for readers")
@pytest.mark.parametrize("data,parsed", [(b"%PDF-1.4 approved", True), (b"%PDF-1.4 altered", False)])
def test_file_is_hashed_before_parsing(data, parsed):
    open_file = need("content", "open_file")
    seen = []
    open_file(data, approved_sha256=hashlib.sha256(b"%PDF-1.4 approved").hexdigest(), parser=seen.append)
    assert seen == ([data] if parsed else [])


@mark(f"{D4} §3.9 Containment: only HTML, text and PDF are extracted; archives are never unpacked")
@pytest.mark.parametrize("data,content_type", [
    (b"PK\x03\x04", "application/zip"), (b"\x1f\x8b\x08", "application/gzip"), (b"MZ\x90", "application/octet-stream"),
    (b"\x89PNG", "image/png"), (b"alert(1)", "application/javascript"), (b"PK\x03\x04", "application/pdf"),
])
def test_other_content_types_are_refused(data, content_type):
    extract_text = need("content", "extract_text")
    with pytest.raises(ValueError):
        extract_text(data, content_type)


@mark(f"{D4} §3.9 Containment: readers get plain text and an outbound link, never relayed source material")
def test_reader_view_relays_nothing():
    reader_view = need("content", "reader_view")
    page = (b'<html><script src="/x.js"></script><img src="/x.png"><iframe src="/f"></iframe>'
            b'<a href="/payload.exe">get</a><p>Visible words</p></html>')
    view = reader_view(DOJ, page, "text/html")
    assert set(view) == {"text", "link"} and view["link"]["href"] == DOJ
    assert "Visible words" in view["text"]
    assert not any(s in view["text"] for s in ("<", "x.js", "x.png", "payload.exe"))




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
