from corroborate import review, site, store
from corroborate.model import Document, Exhibit, Inquiry, new_id

HOSTILE = '"><script>alert(1)</script><img src=x onerror=alert(1)>{{ 7*7 }}'


def test_pages_escape_hostile_text(tmp_path):
    store.init_collection(tmp_path)
    document = Document(id=new_id("doc"), title=HOSTILE, notes=HOSTILE)
    store.save_record(tmp_path, document)
    exhibit = Exhibit(letter="A", target=document.id, part=HOSTILE)
    inquiry = Inquiry(id=new_id("inq"), title=HOSTILE, note=HOSTILE, exhibits=[exhibit])
    store.save_record(tmp_path, inquiry)

    pages = site._pages(store.load_collection(tmp_path), review.Publication(), True, {})

    assert f"inquiries/{inquiry.id}.html" in pages
    for name, content in pages.items():
        if name.endswith(".html"):
            assert b"<script" not in content and b"<img" not in content
            assert b"PREVIEW. Not reviewed." in content
