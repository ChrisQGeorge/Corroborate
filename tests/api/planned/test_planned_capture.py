"""ADR-0008 (capture, don't upload) + docs/design/02 §7 + 04 §3.4 (SSRF). Proposed seams: app.capture, route POST /api/evidence."""
import pytest
from planned_helpers import ID, mark, need
from starlette.testclient import TestClient

D2 = "docs/design/02-evidence-pointers.md"


@mark("docs/adr/0008-capture-dont-upload.md: contributors submit URLs only; a file upload is refused")
def test_file_upload_refused():
    from app.main import app
    c = TestClient(app, base_url="http://corroborate.test")
    r = c.post("/api/evidence", files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")}, headers=ID)
    assert r.status_code in (415, 422)  # route exists and rejects the media type (not 404/405)


@mark("docs/adr/0008-capture-dont-upload.md: only public http(s) URLs; no file:, ftp:, data: or offline sources")
@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x", "data:text/plain,hi", "javascript:alert(1)", "//example.com/x", ""])
def test_only_http_urls(url):
    validate_url = need("capture", "validate_url")
    with pytest.raises(ValueError):
        validate_url(url)


@mark("docs/design/04-security-and-threat-model.md §3.4/TB4: SSRF guard refuses private, link-local and metadata addresses")
@pytest.mark.parametrize("url", [
    "http://127.0.0.1/x", "http://localhost/x", "http://10.0.0.5/x", "http://192.168.1.1/x", "http://172.16.0.1/x",
    "http://169.254.169.254/latest/meta-data/", "http://[::1]/x", "http://0.0.0.0/x", "http://metadata.google.internal/",
])
def test_ssrf_private_ranges_refused(url):
    check_destination = need("capture", "check_destination")
    with pytest.raises(PermissionError):
        check_destination(url, resolver=lambda host: ["127.0.0.1"] if host in ("localhost",) else [host.strip("[]")])


@mark("docs/design/04-security-and-threat-model.md TB4: DNS is resolved THEN checked; a public name resolving to a private IP is refused; redirects re-checked")
def test_ssrf_dns_rebinding_and_redirects():
    check_destination, follow_redirects = need("capture", "check_destination", "follow_redirects")
    with pytest.raises(PermissionError):
        check_destination("http://innocent.example/x", resolver=lambda h: ["10.1.2.3"])
    hops = {"http://a.example/": "http://169.254.169.254/", "http://169.254.169.254/": None}
    with pytest.raises(PermissionError):
        follow_redirects("http://a.example/", lambda u: hops[u], resolver=lambda h: ["93.184.216.34"] if h == "a.example" else [h])


class FakeWayback:
    def __init__(self, existing=None, can_save=True):
        self.existing, self.can_save, self.saved = existing, can_save, []

    def cdx_lookup(self, url):
        return self.existing

    def save_page_now(self, url):
        if not self.can_save:
            return None
        self.saved.append(url)
        return {"capture_ref": f"https://web.archive.org/web/20261221000000/{url}", "bytes": b"captured-bytes"}


@mark(f"{D2} §7 Capture: reuse an existing Wayback capture before calling Save Page Now")
def test_existing_capture_reused():
    capture = need("capture", "capture")
    wb = FakeWayback(existing={"capture_ref": "https://web.archive.org/web/2024/x", "bytes": b"b"})
    item = capture("https://example.com/x", wayback=wb)
    assert wb.saved == []
    assert item["capture_ref"].startswith("https://web.archive.org/")


@mark(f"{D2} §7 Capture: new capture records capture_ref and the sha256 of the captured bytes")
def test_new_capture_records_hash():
    import hashlib
    capture = need("capture", "capture")
    wb = FakeWayback()
    item = capture("https://example.com/x", wayback=wb)
    assert wb.saved == ["https://example.com/x"]
    assert item["content_sha256"] == hashlib.sha256(b"captured-bytes").hexdigest()
    assert item["review_state"] == "proposed"


@mark(f"{D2} §7 + OD-4 default: if Wayback refuses, the item stays proposed, capture_ref null, NO self-storage")
def test_wayback_refusal_means_page_level_only():
    capture = need("capture", "capture")
    item = capture("https://example.com/private", wayback=FakeWayback(can_save=False))
    assert item["capture_ref"] is None
    assert item["review_state"] == "proposed"
    assert item["content_sha256"] is None
    assert "stored_bytes" not in item and "blob" not in item
