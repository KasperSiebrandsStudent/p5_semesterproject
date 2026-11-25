"""Gold-data and airing-identity checks, without models or network access."""
import copy
import csv
import json

import pytest

from eval.catalogue_metrics.dataset_v2 import DEFAULT, csv_rows, digest, resolve, validate
from eval.benchmark.cases import read_cases


@pytest.fixture
def dataset():
    return json.loads(DEFAULT.read_text())


def test_v2_distribution_and_bilingual_gold(dataset):
    assert validate(dataset) == {"questions": 100, "pairs": 50, "vod_pairs": 36,
                                 "live_pairs": 14, "provider_pairs": {"ARD": 17, "3CAT": 16, "ZDF": 17}}


def test_csv_export_is_current_and_compatible_with_benchmark(dataset):
    with DEFAULT.with_suffix('.csv').open(newline='') as stream:
        assert list(csv.DictReader(stream)) == list(csv_rows(dataset))
    rows = read_cases(DEFAULT.with_suffix('.csv'))
    assert len(rows) == 100
    assert [r['question'] for r in rows] == [c['query'] for c in dataset['cases']]
    assert sum(row['category'] == 'live' for row in rows) == 28
    assert all(row['response_language'] == row['language'] for row in rows)
    # Same title on several channels is not proof of the right live airing.
    assert all(not row['expected_titles'] for row in rows if row['category'] == 'live')


def test_retained_v1_questions_are_unchanged(dataset):
    v1 = json.loads(DEFAULT.with_name('catalogue_bilingual_100_v1.json').read_text())
    old = {row['id']: row for row in v1['cases']}
    retained = [row for row in dataset['cases'] if row.get('legacy_case_id')]
    assert len(retained) == 48
    for row in retained:
        assert row['query'] == old[row['legacy_case_id']]['query']
        assert row['expected'] == old[row['legacy_case_id']]['expected']


def test_saved_gold_can_all_be_resolved_without_positional_uids(dataset):
    for target in dataset['targets']:
        record = {**target['record'], 'uid': 'changed-position'}
        assert resolve(target, [record]) == {'status': 'verified', 'matching_uids': ['changed-position']}


@pytest.mark.parametrize('field', ['channel', 'start_time', 'end_time', 'id', 'description'])
def test_live_identity_does_not_accept_changed_airing_or_evidence(dataset, field):
    target = next(t for t in dataset['targets'] if t['kind'] == 'live')
    changed = {**target['record'], field: 'changed'}
    assert resolve(target, [changed])['status'] == 'absent_or_changed'


def test_same_programme_title_on_other_channel_is_a_different_target(dataset):
    live = [t for t in dataset['targets'] if t['kind'] == 'live' and t['snapshot_title'] == 'Tagesschau']
    assert len(live) == 2
    assert live[0]['record']['channel'] != live[1]['record']['channel']
    assert resolve(live[0], [live[1]['record']])['status'] == 'absent_or_changed'


def test_duplicate_evidence_is_ambiguous_not_verified(dataset):
    target = dataset['targets'][0]
    assert resolve(target, [target['record'], copy.deepcopy(target['record'])])['status'] == 'ambiguous'


def test_gold_at_end_of_airing_is_rejected(dataset):
    target = next(t for t in dataset['targets'] if t['kind'] == 'live')
    for case in dataset['cases']:
        if case['target_id'] == target['target_id']:
            case['expected']['filters']['live'] = target['record']['end_time']
    with pytest.raises(ValueError, match='not on air'):
        validate(dataset)


def test_unknown_audio_is_not_silently_treated_as_german(dataset):
    target = next(t for t in dataset['targets'] if t['kind'] == 'live' and t['source'] == 'ARD')
    assert not target['record']['audio_languages']
    for case in dataset['cases']:
        if case['target_id'] == target['target_id']:
            case['expected']['filters']['audio_language'] = 'de'
    with pytest.raises(ValueError, match='Unsupported language gold'):
        validate(dataset)


def test_modified_evidence_without_revalidation_is_rejected(dataset):
    dataset['targets'][0]['record']['description'] = 'New description'
    with pytest.raises(ValueError, match='Changed evidence'):
        validate(dataset)


def test_bilingual_pair_cannot_have_different_constraints(dataset):
    dataset['cases'][1]['expected']['filters']['source'] = 'ZDF'
    with pytest.raises(ValueError, match='Wrong source'):
        validate(dataset)
