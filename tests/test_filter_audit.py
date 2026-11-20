"""Check requirement preservation separately from execution and missing metadata."""
from copy import deepcopy

import pytest

from eval.filter_audit import evaluate_filters


RECORDS = [
    {'uid': 'ARD:fixture-en', 'source': 'ard', 'duration': 1800, 'audio_languages': ['de'], 'subtitle_languages': ['en']},
    {'uid': 'ARD:fixture-de', 'source': 'ard', 'duration': 1800, 'audio_languages': ['de'], 'subtitle_languages': ['de']},
    {'uid': 'ARD:fixture-unknown', 'source': 'ard', 'duration': 1800, 'audio_languages': ['de'], 'subtitle_languages': []},
]
APPLIED = {'source': 'ard', 'audio_language': 'de', 'max_duration_minutes': '30'}
EXPECTED = dict(APPLIED, subtitle_language='en')


def test_dropped_requirement_does_not_inherit_perfect_applied_score():
    before = deepcopy(RECORDS)
    result = evaluate_filters(RECORDS, APPLIED, EXPECTED, known_match_uids=['ARD:fixture-en'], scope='candidate_pool')
    assert result['applied']['verified_share'] == 1
    assert result['expected']['counts'] == {'match': 1, 'violation': 1, 'unknown': 1}
    assert result['expected']['verified_share'] == pytest.approx(1 / 3)
    assert result['filter_changes']['missing'] == {'subtitle_language': 'en'}
    assert result['known_match_recall']['value'] == 1
    assert result['scope'] == 'candidate_pool'
    assert RECORDS == before


def test_no_gold_requirements_are_inferred_from_router_output():
    result = evaluate_filters(RECORDS, APPLIED)
    assert result['applied']['verified_share'] == 1
    assert result['expected']['status'] == 'not_evaluated'
    assert result['filter_changes'] is None


def test_explicit_no_requirements_are_not_a_perfect_score():
    result = evaluate_filters(RECORDS, {}, {})
    assert result['expected']['status'] == 'not_applicable'
    assert result['expected']['verified_share'] is None


def test_empty_results_have_no_compliance_but_miss_known_matches():
    result = evaluate_filters([], EXPECTED, EXPECTED, known_match_uids=['ARD:fixture-en'])
    assert result['expected']['status'] == 'empty_results'
    assert result['expected']['verified_share'] is None
    assert result['expected']['counts'] == {'match': 0, 'violation': 0, 'unknown': 0}
    assert result['known_match_recall']['value'] == 0


def test_empty_known_set_does_not_claim_full_recall():
    assert evaluate_filters([], {}, known_match_uids=[])['known_match_recall']['value'] is None


@pytest.mark.parametrize('duration', [None, 0, -1, True, '30 min', 'nan', 'inf'])
def test_missing_or_invalid_duration_is_unknown(duration):
    out = evaluate_filters([dict(RECORDS[0], duration=duration)], {'max_duration_minutes': 30})['applied']
    assert out['counts'] == {'match': 0, 'violation': 0, 'unknown': 1}


def test_duration_boundary_numeric_strings_and_case_normalisation():
    records = [dict(RECORDS[0], duration='1800'), dict(RECORDS[0], uid='ARD:long', duration=1801)]
    out = evaluate_filters(records, {'source': 'ARD', 'audio_language': 'DE', 'max_duration_minutes': 30})['applied']
    assert out['counts'] == {'match': 1, 'violation': 1, 'unknown': 0}


@pytest.mark.parametrize('limit', [2026, 30.5, 0, -1, True, 'nan'])
def test_invalid_filter_plan_is_not_scored_as_a_programme_requirement(limit):
    filters = {'max_duration_minutes': limit}
    out = evaluate_filters(RECORDS, filters, filters, known_match_uids=['ARD:fixture-en'])
    assert out['expected']['status'] == 'invalid_filters'
    assert out['expected']['verified_share'] is None
    assert out['expected']['rows'] == []
    assert out['known_match_recall']['value'] is None


def test_a_known_violation_keeps_unknown_fields_visible():
    out = evaluate_filters([RECORDS[2]], {'audio_language': 'ca', 'subtitle_language': 'en'})['applied']
    assert out['counts'] == {'match': 0, 'violation': 1, 'unknown': 0}
    assert [check['status'] for check in out['rows'][0]['checks']] == ['violation', 'unknown']


def test_unsupported_requirement_cannot_silently_pass():
    out = evaluate_filters([RECORDS[0]], {'rating': 4})['applied']
    assert out['unsupported_fields'] == ['rating']
    assert out['counts']['unknown'] == 1


def test_changed_and_unrequested_filters_are_reported():
    out = evaluate_filters(RECORDS, {'source': 'ard', 'audio_language': 'en', 'subtitle_language': 'es'},
                           {'source': 'ARD', 'subtitle_language': 'en'})
    assert out['filter_changes'] == {
        'missing': {}, 'changed': {'subtitle_language': {'expected': 'en', 'applied': 'es'}},
        'extra': {'audio_language': 'en'},
    }


def test_native_ids_are_not_substituted_for_snapshot_uids():
    records = [dict(RECORDS[0], source_id='native-other-id')]
    out = evaluate_filters(records, EXPECTED, EXPECTED, known_match_uids=['native-other-id'])
    assert out['known_match_recall']['value'] == 0
    row = out['expected']['rows'][0]
    assert row['uid'] == 'ARD:fixture-en' and row['source_id'] == 'native-other-id'


def test_missing_returned_identity_is_not_scored_as_certain_recall():
    records = [dict(RECORDS[0], uid=None)]
    out = evaluate_filters(records, EXPECTED, EXPECTED, known_match_uids=['ARD:fixture-en'])
    assert out['known_match_recall']['value'] is None
    assert out['known_match_recall']['reason'] == 'unidentified_records'


def test_invalid_applied_filters_do_not_get_a_recall_score_from_supplied_records():
    out = evaluate_filters(RECORDS, {'max_duration_minutes': 2026}, EXPECTED,
                           known_match_uids=['ARD:fixture-en'])
    assert out['known_match_recall']['value'] is None
    assert out['known_match_recall']['reason'] == 'invalid_applied_filters'


def test_empty_tuple_and_whitespace_are_missing_metadata():
    out = evaluate_filters([dict(RECORDS[0], subtitle_languages=(), source='  ')],
                           {'subtitle_language': 'en', 'source': 'ard'})['applied']
    assert all(check['status'] == 'unknown' for check in out['rows'][0]['checks'])


def test_known_id_iterator_is_not_consumed_during_validation():
    out = evaluate_filters(RECORDS, APPLIED, known_match_uids=iter(['ARD:fixture-en']))
    assert out['known_match_recall']['known'] == 1
    assert out['known_match_recall']['value'] == 1


def test_report_preserves_all_five_demonstration_states():
    import json
    from pathlib import Path
    from eval.filter_audit_report import markdown, run_report

    document = json.loads((Path(__file__).parents[1] / 'eval/cases/filter_audit_v1.json').read_text())
    document['reference'] = {'snapshot': 'explicit-fixture-reference'}
    document['cases'][0]['question'] = 'Find programmes with English subtitles'
    report = run_report(document)
    rows = {case['id']: case for case in json.loads(json.dumps(report))['cases']}
    assert rows['dropped_subtitle_requirement']['expected']['counts'] == {'match': 1, 'violation': 1, 'unknown': 1}
    assert rows['expected_requirements_not_supplied']['expected']['status'] == 'not_evaluated'
    assert rows['no_hard_requirements']['expected']['status'] == 'not_applicable'
    assert rows['invalid_duration_plan']['expected']['status'] == 'invalid_filters'
    assert rows['empty_results_with_known_matches']['known_match_recall']['value'] == 0
    assert rows['dropped_subtitle_requirement']['question'] == document['cases'][0]['question']
    assert report['reference'] == document['reference']
    assert 'not_evaluated' in markdown(report)
