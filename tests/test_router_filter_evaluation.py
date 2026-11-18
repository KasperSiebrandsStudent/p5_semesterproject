import json
from types import SimpleNamespace

import pytest

from eval.router_filters import DEFAULT_CASES, assess, main, summarize
from models.decision import DecisionModel
from models.query_builder import load_template


RECORDS = [
    {'id': 'one', 'source': '3cat', 'duration': 3600, 'subtitle_languages': ['en'], 'audio_languages': ['ca']},
    {'id': 'two', 'source': '3cat', 'duration': 7200, 'subtitle_languages': ['ca'], 'audio_languages': ['ca']},
    {'id': 'three', 'source': '3cat', 'duration': None, 'subtitle_languages': [], 'audio_languages': []},
    {'id': 'four', 'source': 'ard', 'duration': 3600, 'subtitle_languages': ['de'], 'audio_languages': ['de']},
]
CASE = {'id': 'sub_da', 'pair_id': 'sub', 'language': 'da', 'question': 'Find programmer med engelske undertekster fra 3Cat.',
        'expected_tool': 'search_db', 'expected_filters': {'source': '3cat', 'subtitle_language': 'en'}}


def builder():
    model = DecisionModel.__new__(DecisionModel)
    model.template = load_template()
    return model


def test_language_filter_execution_is_separate_from_router_failure():
    result = assess(CASE, {'tool': 'llm_answer'}, RECORDS, builder())
    assert not result['tool_ok']
    assert result['known_arguments_execution']['match'] == 1
    assert result['known_arguments_execution']['violation'] == 0
    assert result['route_filter_execution']['recall'] == 0
    assert result['route_filter_execution']['compliance'] is None


def test_lost_subtitle_filter_records_violations_unknown_and_applied_gap():
    result = assess(CASE, {'tool': 'search_db', 'filters': {'source': '3cat'}}, RECORDS, builder())
    assert result['route_filter_check']['missing_or_changed'] == {'subtitle_language': 'en'}
    execution = result['route_filter_execution']
    assert (execution['match'], execution['violation'], execution['unknown']) == (1, 1, 1)
    assert execution['recall'] == 1  # high recall alone does not mean the filter was enforced
    assert not result['applied_filters_ok']


def test_correct_filter_removes_nonmatches_and_unknowns():
    result = assess(CASE, {'tool': 'search_db', 'filters': CASE['expected_filters']}, RECORDS, builder())
    assert result['applied_filters_ok']
    assert result['route_filter_execution']['compliance'] == 1
    assert result['route_filter_execution']['missing_ids'] == []


def test_unsupported_duration_is_not_scored_as_a_supported_model_failure():
    case = dict(CASE, expected_filters={'source': '3cat', 'max_duration_minutes': 90})
    result = assess(case, {'tool': 'search_db', 'filters': case['expected_filters']}, RECORDS, builder())
    assert result['unsupported_fields'] == ['max_duration_minutes']
    assert result['route_filters_ok'] and not result['applied_filters_ok']
    summary = summarize([dict(case, route={'tool': 'search_db'}, assessment=result)])
    assert summary['supported_schema_cases'] == 0
    assert summary['unsupported_schema_cases'] == 1


def test_errors_stay_in_supported_case_denominator():
    summary = summarize([dict(CASE, error='server timeout', schema_status='supported')])
    assert summary['supported_schema_cases'] == 1
    assert summary['supported_route_filters_ok'] == 0
    assert summary['errors'] == 1


def test_da_en_disagreement_in_extra_filter_is_visible():
    rows = []
    for language, filters in [('da', {'source': '3cat'}), ('en', {'source': '3cat', 'cast': 'English subtitles'})]:
        route = {'tool': 'search_db', 'filters': filters}
        rows.append(dict(CASE, language=language, route=route, assessment=assess(CASE, route, RECORDS, builder())))
    assert summarize(rows)['pair_differences'] == ['sub']


def test_bilingual_suite_has_equal_expected_filters_and_separate_duration_cases():
    suite = json.loads(DEFAULT_CASES.read_text())
    assert len({row['id'] for row in suite['cases']}) == 8
    pairs = {}
    for case in suite['cases']:
        pairs.setdefault(case['pair_id'], []).append(case)
    assert len(pairs) == 4
    for rows in pairs.values():
        assert {r['language'] for r in rows} == {'da', 'en'}
        assert rows[0]['expected_filters'] == rows[1]['expected_filters']


def inputs(tmp_path):
    suite = tmp_path / 'suite.json'
    suite.write_text(json.dumps({'id': 'offline-test', 'cases': [CASE]}))
    snapshot = tmp_path / 'records.json'
    snapshot.write_text(json.dumps(RECORDS))
    return suite, snapshot


def test_replay_is_offline_saves_evidence_and_does_not_overwrite(tmp_path, monkeypatch):
    from models import decision
    # Any use of the model client fails this test.
    monkeypatch.setattr(decision, 'client', object())
    suite, snapshot = inputs(tmp_path)
    capture = tmp_path / 'capture.json'
    capture.write_text(json.dumps({'model': 'recorded-base', 'cases': [
        {'query': CASE['question'], 'expected': CASE['expected_filters'],
         'route': {'tool': 'search_db', 'filters': CASE['expected_filters']}}]}))
    args = ['router-filters', '--cases', str(suite), '--snapshot', str(snapshot),
            '--replay', str(capture), '--output', str(tmp_path / 'results')]
    monkeypatch.setattr('sys.argv', args)
    main()
    report = json.loads((tmp_path / 'results/report.json').read_text())
    assert report['summary']['supported_route_filters_ok'] == 1
    assert len(report['snapshot_sha256']) == 64
    assert report['mode'] == 'replay'
    with pytest.raises(SystemExit):
        main()


def test_missing_model_fails_before_loading_or_pulling(tmp_path, monkeypatch):
    import ollama
    suite, snapshot = inputs(tmp_path)
    monkeypatch.setattr(ollama, 'Client', lambda **kwargs: SimpleNamespace(list=lambda: {'models': [{'model': 'existing-base'}]}))
    monkeypatch.setattr('sys.argv', ['router-filters', '--cases', str(suite), '--snapshot', str(snapshot),
                                   '--model', 'not-installed', '--output', str(tmp_path / 'results')])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert not (tmp_path / 'results/report.json').exists()


def test_live_capture_records_model_and_prompt_settings_without_real_model(tmp_path, monkeypatch):
    import ollama
    from models import decision
    suite, snapshot = inputs(tmp_path)
    fake = SimpleNamespace(list=lambda: {'models': [{'model': 'existing-base', 'digest': 'digest-one'}]})
    monkeypatch.setattr(ollama, 'Client', lambda **kwargs: fake)
    monkeypatch.setattr(decision.DecisionModel, 'route', lambda self, question, trace: {
        'tool': 'search_db', 'filters': CASE['expected_filters']})
    monkeypatch.setattr('sys.argv', ['router-filters', '--cases', str(suite), '--snapshot', str(snapshot),
                                   '--model', 'existing-base', '--output', str(tmp_path / 'results')])
    main()
    report = json.loads((tmp_path / 'results/report.json').read_text())
    assert report['model'] == 'existing-base' and report['model_digest'] == 'digest-one'
    assert report['generation_options']['temperature'] == 0
    assert len(report['prompt_sha256']) == 64 and len(report['tools_sha256']) == 64
    assert 'models/tool.py' in report['code_sha256']
