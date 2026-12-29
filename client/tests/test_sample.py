from corroborate import checks, store


def test_the_sample_loads_cleanly_and_reads_as_described(tmp_path):
    store.copy_sample(tmp_path / "sample")
    collection = store.load_collection(tmp_path / "sample")
    assert not collection.errors
    assert (len(collection.documents), len(collection.inquiries)) == (7, 2)
    assert collection.info.licence == "CC0-1.0"
    when, where = sorted(collection.inquiries.values(), key=lambda i: i.title)
    assert len(when.lines) == 8 and checks.state_of(collection, when.id).label == "complete"
    assert checks.state_of(collection, where.id).label == "hypothesis"
    assert when.id in [exhibit.target for exhibit in where.exhibits]
    for inquiry in (when, where):
        assert checks.problems(collection, inquiry.id) == []
    for text in [collection.info.note, when.note, where.note]:
        assert "Not checked against the sources" in text


def test_only_justice_gov_documents_carry_a_link_and_number(tmp_path):
    store.copy_sample(tmp_path)
    for document in store.load_collection(tmp_path).documents.values():
        if document.url:
            assert document.url.startswith("https://www.justice.gov/")
            assert document.source_id in document.url
        else:
            assert not document.source_id and not document.publisher
