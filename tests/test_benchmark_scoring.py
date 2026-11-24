"""Regression cases for comparison operators and repeated title judgments."""
from itertools import product

import pytest

from eval.benchmark.scores import norm, ranking_scores, score_route, score_search
from eval.metrics import dcg


def search_case(**values):
    return {'expected_tool': 'search_db', 'expected_query': None,
            'expected_filters': None, 'expected_titles': {}, **values}


@pytest.mark.parametrize('wanted,actual', [
    ('>3', '<3'), ('>=3', '<=3'), ('>3', '>=3'), ('<3', '<=3'),
    ('>=3', '3'), ('>-3', '>3'), ('>=3.000001', '>=3.000002'),
    ('3.000001', '3.000002'), ('>=3', '>=3e0'), ('>=3', '≥3'),
])
def test_wrong_comparison_is_not_a_correct_filter(wanted, actual):
    case = search_case(expected_filters={'rating': wanted})
    observation = {'route': {'tool': 'search_db', 'filters': {'rating': actual}}}
    result = score_route(case, observation)
    assert result['filters_exact'] is False
    assert result['filters_precision'] == result['filters_recall'] == result['filters_f1'] == 0
    assert result['filters_missing'] and result['filters_extra']


@pytest.mark.parametrize('wanted,actual', [
    ('ARD', 'ard'), (30, '30.0'), ('>=3', ' >= 3.00 '),
    ('<3.5', '< 3.50'), ('<=100', '<= 100.00'),
])
def test_equivalent_canonical_filter_values_still_match(wanted, actual):
    assert norm(wanted) == norm(actual)


def test_a_series_title_label_is_credited_only_once():
    result = ranking_scores(['Tatort: Episode 1', 'Tatort: Episode 2'], {'Tatort': 3}, 5)
    # the repeated episode gets no gain, so only 1 of the 5 places counts as a hit for precision@5
    assert result == {'precision': 0.2, 'hit': 1.0, 'ndcg': 1.0, 'recall': 1.0, 'reciprocal_rank': 1.0, 'first_rank': 1}


def test_duplicate_hits_keep_their_rank_positions_without_gaining_extra_credit():
    expected = {'Dream Scenario': 3, 'Nikita': 1}
    with_duplicate = ranking_scores(['Dream Scenario', 'Dream Scenario', 'Nikita'], expected, 3)
    without_duplicate = ranking_scores(['Dream Scenario', 'Nikita'], expected, 3)
    assert with_duplicate['ndcg'] == pytest.approx(dcg([3, 0, 1], 3) / dcg([3, 1], 3))
    assert 0 < with_duplicate['ndcg'] < without_duplicate['ndcg'] == 1.0
    assert with_duplicate['recall'] == 1.0


def test_one_programme_does_not_fill_two_overlapping_title_labels():
    expected = {'Tatort': 1, 'Tatort: Murot': 3}
    case = search_case(expected_titles=expected)
    observation = {
        'found': [{'title': 'Tatort: Murot'}],
        'ranking': [{'title': 'Tatort: Murot'}],
        'shown': [{'title': 'Tatort: Murot'}],
    }
    result = score_search(case, observation)
    assert result['found_recall'] == result['ranking_recall'] == result['titles_shown'] == 0.5
    assert result['titles_missing'] == ['Tatort']


def test_overlapping_labels_of_equal_grade_prefer_the_specific_title():
    expected = {'Tatort': 3, 'Tatort: Murot': 3}
    result = score_search(search_case(expected_titles=expected), {
        'found': [{'title': 'Tatort: Murot'}, {'title': 'Tatort: Murot'}],
        'shown': [{'title': 'Tatort: Murot'}], 'ranking': [],
    })
    assert result['found_recall'] == result['titles_shown'] == 0.5
    assert result['titles_missing'] == ['Tatort']


def test_different_expected_programmes_can_each_receive_credit():
    result = ranking_scores(['Tatort: Murot', 'Tatort: Berlin'], {'Tatort': 1, 'Tatort: Murot': 3}, 5)
    assert result['ndcg'] == 1.0 and result['recall'] == 1.0


def test_repeats_outside_the_cutoff_cannot_change_the_score():
    expected = {'Tatort': 3, 'Nikita': 1}
    assert ranking_scores(['unrelated', 'Nikita', 'Tatort'], expected, 2) == ranking_scores(
        ['unrelated', 'Nikita'], expected, 2)


def test_no_relevant_judgments_remain_unscored_for_ndcg():
    result = ranking_scores(['not relevant'], {'not relevant': 0}, 5)
    assert result['ndcg'] is None and result['recall'] is None
    assert result['reciprocal_rank'] == 0 and result['first_rank'] is None


def test_ndcg_stays_in_range_across_repetitions_overlaps_and_cutoffs():
    expected = {'Tatort': 1, 'Tatort: Murot': 3, 'Nikita': 2}
    for titles in product(['Tatort', 'Tatort: Murot', 'Nikita', 'unrelated'], repeat=4):
        for k in range(1, 5):
            result = ranking_scores(titles, expected, k)
            assert 0 <= result['ndcg'] <= 1, (titles, k, result)
            assert 0 <= result['recall'] <= 1
