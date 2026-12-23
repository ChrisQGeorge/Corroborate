"""ADR-0008 (submit links, don't upload) + docs/design/02 §7. Proposed seams: app.links, route POST /api/catalog/proposals.

Source reading, link checking and flags are in test_planned_evidence_links.py.
"""
import pytest
from planned_helpers import ID, mark, need
from starlette.testclient import TestClient

WRITE = {**ID, "X-Requested-With": "corroborate", "Origin": "http://corroborate.test"}


@mark("docs/adr/0008-capture-dont-upload.md: contributors submit URLs only; a file upload is refused")
def test_file_upload_refused():
    from app.main import app
    c = TestClient(app, base_url="http://corroborate.test")
    r = c.post("/api/catalog/proposals", files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")}, headers=WRITE)
    assert r.status_code in (415, 422)  # route exists and rejects the media type (not 404/405)


@mark("docs/adr/0008-capture-dont-upload.md: only public http(s) URLs; no file:, ftp:, data: or offline sources")
@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x", "data:text/plain,hi", "javascript:alert(1)", "//example.com/x", ""])
def test_only_http_urls(url):
    validate_url = need("links", "validate_url")
    with pytest.raises(ValueError):
        validate_url(url)
