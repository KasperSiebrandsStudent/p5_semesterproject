from copy import deepcopy

import pytest

from models.catalogue_presentation import release_year, title_presentation
from retrieval.bm25 import format_for_llm


@pytest.mark.parametrize('value', [None, '', '?', 'unknown', '2023garbage', '0000', True])
def test_unknown_or_invalid_year_is_omitted(value):
    movie = {'uid': 'ARD:1', 'title': 'Real title', 'releaseDate': value}
    assert release_year(movie) is None
    header = format_for_llm([{'movie': movie}]).splitlines()[0]
    assert header == '- [ARD:1] Real title'


@pytest.mark.parametrize('value', ['2023', 2023, '2023-11-24T20:00:00Z'])
def test_supplied_year_is_preserved(value):
    movie = {'uid': 'ARD:1', 'title': 'Real title', 'releaseDate': value}
    assert format_for_llm([{'movie': movie}]).splitlines()[0] == '- [ARD:1] Real title (2023)'


def test_a_real_question_mark_in_a_source_title_is_preserved():
    movie = {'uid': 'ARD:1', 'title': 'Who (?)'}
    assert format_for_llm([{'movie': movie}]).splitlines()[0] == '- [ARD:1] Who (?)'


@pytest.mark.parametrize(('language', 'expected'), [
    ('da', 'Programtitel mangler — sæson 1, episode 12'),
    ('en', 'Programme title unavailable — season 1, episode 12'),
    ('de', 'Sendungstitel nicht verfügbar — Staffel 1, Folge 12'),
])
def test_pure_episode_code_gets_an_honest_localized_label(language, expected):
    movie = {'uid': '3CAT:1', 'title': 'T1xC12', 'season_number': 1, 'episode_number': 12}
    before = deepcopy(movie)
    shown = title_presentation(movie, language)
    assert shown['title'] == expected
    assert shown['title_is_placeholder'] and shown['original_title'] == 'T1xC12'
    assert movie == before


@pytest.mark.parametrize('title', ['T1xC12 - De pel·lícula', '01T1xC12 - De pel·lícula', 'T1×C12 — De pel·lícula'])
def test_known_name_after_a_3cat_episode_prefix_is_preserved(title):
    shown = title_presentation({'source': '3cat', 'title': title}, 'da')
    assert shown['title'] == 'De pel·lícula' and shown['original_title'] == title
    assert not shown['title_is_placeholder']


def test_other_titles_and_conflicting_episode_metadata_are_not_guessed():
    assert title_presentation({'source': 'ard', 'title': 'T1xC12'}, 'da')['title'] == 'T1xC12'
    assert title_presentation({'source': '3cat', 'title': 'T1xC12abc'}, 'da')['title'] == 'T1xC12abc'
    assert title_presentation({'source': '3cat', 'title': 'T1xC12', 'season_number': 2}, 'da')['title'] == 'Programtitel mangler'
    assert title_presentation({'source': '3cat', 'title': ''}, 'de')['title'] == 'Sendungstitel nicht verfügbar'


def test_graph_passes_response_language_to_context_formatter():
    from eval.tracing import Trace
    from orchestrator.nodes import Nodes
    state = {'trace': Trace('hunde'), 'route': {}, 'response_language': 'de',
             'entries': [{'movie': {'uid': '3CAT:1', 'title': 'T1xC1', 'genres': 'cuines'}}]}
    context = Nodes(None, None).format_context(state)['context']
    assert 'Genres: cuines' in context and 'Staffel 1, Folge 1' in context


def test_api_card_retains_original_values_and_matches_model_display_title():
    from ui.pipeline import result
    movie = {'uid': '3CAT:1', 'source': '3cat', 'title': 'T1xC1', 'genres': 'cuines'}
    state = {'query': 'hunde', 'response_language': 'da', 'answer': 'Et program [3CAT:1]',
             'entries': [{'movie': movie}], 'report': {'cited': ['3CAT:1']}}
    record = {'query': 'hunde', 'steps': [], 'operations': [], 'timing': {'total_seconds': 1}}
    card = result(state, record)['programmes'][0]
    assert card['title'] == 'Programtitel mangler — sæson 1, episode 1'
    assert card['original_title'] == 'T1xC1'
    assert movie['title'] == 'T1xC1' and movie['genres'] == 'cuines'


def test_genre_handling_is_unchanged_for_this_limited_rollout():
    movie = {'uid': '3CAT:1', 'title': 'T1xC1', 'genres': 'cuines'}
    context = format_for_llm([{'movie': movie}], response_language='da')
    assert 'Genres: cuines' in context
    assert 'Madlavning' not in context
    assert '(?)' not in context and 'T1xC1' not in context
