from corroborate import checks, store


def test_the_sample_loads_cleanly_and_reads_as_described(tmp_path):
    store.copy_sample(tmp_path / "sample")
    archive = store.load_archive(tmp_path / "sample")
    assert not archive.errors
    assert (len(archive.documents), len(archive.inquiries)) == (7, 2)
    assert archive.info.licence == "CC0-1.0"
    when, where = sorted(archive.inquiries.values(), key=lambda i: i.title)
    assert len(when.lines) == 8 and checks.state_of(archive, when.id).label == "complete"
    assert checks.state_of(archive, where.id).label == "hypothesis"
    assert when.id in [exhibit.target for exhibit in where.exhibits]
    for inquiry in (when, where):
        assert checks.problems(archive, inquiry.id) == []
    for text in [archive.info.note, when.note, where.note]:
        assert "Not checked against the sources" in text


def test_only_justice_gov_documents_carry_a_link_and_number(tmp_path):
    store.copy_sample(tmp_path)
    for document in store.load_archive(tmp_path).documents.values():
        if document.url:
            assert document.url.startswith("https://www.justice.gov/")
            assert document.source_id in document.url
        else:
            assert not document.source_id and not document.publisher
