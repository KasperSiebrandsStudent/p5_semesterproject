from models.query_builder import availability_status, matches, run_query
from retrieval.bm25_core import BM25


def test_country_filter_and_expiry():
    spec = {"mode": "availability", "field": "publication_region"}
    assert matches({"publication_region": "world"}, spec, "DK")
    assert matches({"publication_region": "DK", "available_until": "2099-01-01T00:00:00Z"}, spec, "DK")
    assert not matches({"publication_region": "DE"}, spec, "DK")
    assert matches({}, spec, "DK")
    assert availability_status({}, "DK") == "unknown"
    assert availability_status({"publication_region": "world"}, "DK") == "unknown"
    assert availability_status({"publication_region": "world", "available_until": "2099-01-01T00:00:00Z"}, "DK") == "available"
    assert not matches({"publication_region": "world", "available_until": "2000-01-01T00:00:00Z"}, spec, "DK")
    assert matches({"publication_region": "world", "available_until": "invalid"}, spec, "DK")
    assert availability_status({"publication_region": "world", "available_until": "invalid"}, "DK") == "unknown"


def test_country_filter_applied_before_limit():
    records = [
        {"title": "Drama", "publication_region": "DE"},
        {"title": "Drama", "publication_region": "world"},
    ]
    index = BM25(records, field_config={})
    results = run_query(index, [({"mode": "availability", "field": "publication_region"}, "DK")], limit=1)
    assert [movie for _, movie in results] == [records[1]]


def test_programme_is_unavailable_before_start():
    from datetime import datetime, timezone
    record = {'publication_region': 'world', 'available_from': '2026-11-25T12:00:00Z',
              'available_until': '2026-12-01T12:00:00Z'}
    assert availability_status(record, 'DK', now=datetime(2026, 11, 24, tzinfo=timezone.utc)) == 'unavailable'
    assert availability_status(record, 'DK', now=datetime(2026, 11, 26, tzinfo=timezone.utc)) == 'available'
