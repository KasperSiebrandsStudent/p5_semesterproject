import json
from pathlib import Path

import pytest

from eval.catalogue_audit import check_route, evidence_digest, resolve_target, summarize, validate_dataset

DATA = Path(__file__).resolve().parents[1] / 'eval/cases/catalogue_bilingual_100_v1.json'


def sample():
    return {'category': 'title_lookup', 'expected': {'tool': 'search_db',
            'filters': {'source': 'ARD', 'subtitle_language': 'de', 'max_duration_minutes': 140},
            'title': 'Dream Scenario'}}


def route():
    return {'tool': 'search_db', 'query': 'Dream Scenario',
            'filters': {'source': 'ard', 'subtitle_language': 'de', 'max_duration_minutes': '140'}}


def test_gold_has_100_unique_questions_50_pairs_and_supported_requirements():
    assert validate_dataset(json.loads(DATA.read_text())) == {'questions': 100, 'pairs': 50, 'targets': 50}


def test_good_route_preserves_title_and_requirements():
    assert check_route(sample(), route())['structured_pass']


@pytest.mark.parametrize('change', ['tool', 'missing', 'wrong', 'extra', 'lost_title', 'operator'])
def test_routing_defects_are_not_credited_as_success(change):
    actual = route()
    if change == 'tool': actual['tool'] = 'llm_answer'
    if change == 'missing': del actual['filters']['subtitle_language']
    if change == 'wrong': actual['filters']['source'] = '3CAT'
    if change == 'extra': actual['filters']['audio_language'] = 'en'
    if change == 'lost_title': actual['query'] = 'dreams'
    if change == 'operator': actual['filters']['max_duration_minutes'] = '>140'
    assert not check_route(sample(), actual)['structured_pass']


def test_topic_translation_is_not_automatically_claimed_correct():
    case = {'category': 'content_clue', 'expected': {'tool': 'search_db', 'filters': {'source': 'ARD'}}}
    actual = {'tool': 'search_db', 'query': 'completely unrelated text', 'filters': {'source': 'ARD'}}
    score = check_route(case, actual)
    assert score['structured_pass']
    assert score['topic_review'] == 'pending'


def test_wrong_title_filter_on_topic_question_is_reported():
    case = {'category': 'content_clue', 'expected': {'tool': 'search_db', 'filters': {'source': 'ARD'}}}
    assert not check_route(case, route())['structured_pass']


def test_target_identity_survives_uid_change_but_not_evidence_change():
    fields = ['description', 'duration']
    movie = {'source': '3CAT', 'title': 'Beth Rodergas', 'description': 'Original evidence', 'duration': 1870, 'uid': '3CAT:999'}
    target = {'source': '3CAT', 'snapshot_title': 'T1xC1 - Beth Rodergas',
              'runtime_uid_at_validation': '3CAT:14', 'evidence_sha256': evidence_digest(movie, fields)}
    assert resolve_target(target, [movie], fields) == {'status': 'verified', 'matching_uids': ['3CAT:999']}
    changed = dict(movie, description='Changed evidence')
    assert resolve_target(target, [changed], fields)['status'] == 'absent_or_changed'
    assert resolve_target(target, [movie, dict(movie, uid='3CAT:998')], fields)['status'] == 'ambiguous'


def test_gold_rejects_pair_with_different_constraints():
    data = json.loads(DATA.read_text())
    data['cases'][1]['expected']['filters']['source'] = '3CAT'
    with pytest.raises(AssertionError): validate_dataset(data)


def test_language_summary_does_not_count_catalogue_drift_as_retrieval_failure():
    rows = [{'id': 'a-da', 'pair_id': 'a', 'language': 'da', 'check': {'structured_pass': True, 'tool_pass': True},
             'retrieval': {'status': 'not_scored_catalogue_drift'}},
            {'id': 'a-en', 'pair_id': 'a', 'language': 'en', 'check': {'structured_pass': False, 'tool_pass': False},
             'retrieval': {'status': 'not_searched', 'hit_at_5': False}}]
    summary = summarize(rows)
    assert summary['by_language']['da']['retrieval_scored'] == 0
    assert summary['by_language']['en']['retrieval_scored'] == 1
    assert summary['pairs'][0]['structured_disagreement']
    assert summary['pairs'][0]['same_top_5_order'] is None


def test_csv_is_compatible_with_existing_benchmark_and_preserves_question_order():
    from eval.benchmark import read_cases
    data = json.loads(DATA.read_text())
    rows = read_cases(DATA.with_suffix('.csv'))
    assert len(rows) == 100
    assert [r['question'] for r in rows] == [c['query'] for c in data['cases']]
