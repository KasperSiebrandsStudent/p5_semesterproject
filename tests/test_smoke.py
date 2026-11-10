from types import SimpleNamespace

from eval.smoke import cases_for, check_trace, run
from models.query_builder import load_template
import pytest


@pytest.fixture(autouse=True)
def psm_format(monkeypatch):
    monkeypatch.setenv('CATALOG_FORMAT', 'psm-jsonl')


def test_cases_are_selected_from_the_actual_release():
    rows = {p: [{'uid': f'{p}:{i}', 'title': f'{p} actual title {i}', 'duration_s': 900,
                 'audio_languages': ['de'], 'subtitle_languages': ['en']} for i in range(12)]
            for p in ('3cat', 'ard')}
    cases = cases_for(rows)
    assert len([case for case in cases if case.get('expected_uid')]) == 20
    assert len(cases) == 27
    assert all(case['expected_uid'] in case['query'] or 'actual title' in case['query']
               for case in cases if case.get('expected_uid'))


def test_trace_check_catches_missing_filter_and_wrong_provider():
    trace = SimpleNamespace(record={'steps': [{'data': {
        'route': {'tool': 'search_db', 'filters': {}}, 'answer': 'Title [3cat:1]',
        'cited': ['3cat:1'], 'invalid': [], 'uncited': []}}],
        'marks': {'database_search_done': 1, 'llm_answer_done': 2}})
    case = {'tool': 'search_db', 'filters': {'source': 'ard'}, 'expected_uid': 'ard:1'}
    checks, _ = check_trace(case, trace, {'3cat': [(1, {'uid': '3cat:1', 'source_psm': '3cat'})]}, load_template())
    assert not checks['requested_filters_extracted']
    assert not checks['retrieved_rows_satisfy_request']
    assert not checks['expected_title_retrieved']
    assert not checks['expected_title_cited']


def test_successful_title_trace_passes():
    trace = SimpleNamespace(record={'steps': [{'data': {
        'route': {'tool': 'search_db', 'filters': {'source': 'ard'}}, 'answer': 'Title [ard:1]',
        'cited': ['ard:1'], 'invalid': [], 'uncited': [], 'verdict': 'OK'}}],
        'marks': {'database_search_done': 1, 'llm_answer_done': 2}})
    case = {'tool': 'search_db', 'filters': {'source': 'ard'}, 'expected_uid': 'ard:1'}
    checks, verdict = check_trace(case, trace, {'ard': [(1, {'uid': 'ard:1', 'source_psm': 'ard'})]}, load_template())
    assert all(checks.values()) and verdict == 'OK'


def test_wrong_release_stops_before_any_model_calls(tmp_path, monkeypatch):
    import json
    import retrieval.bm25
    for key, value in {'DATA_BACKEND': 'minio', 'MINIO_RELEASE': 'psm-daily', 'RETRIEVAL_DENSE': 'false'}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(retrieval.bm25, 'BM25Search', lambda: SimpleNamespace(release={'release': 'old'}))
    with pytest.raises(ValueError, match='Active release'):
        run(tmp_path / 'run', 'expected-new-release')
    report = json.loads((tmp_path / 'run/report.json').read_text())
    assert report['status'] == 'failed' and report['cases'] == []
    assert 'models' not in report
