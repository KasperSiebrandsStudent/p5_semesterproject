"""Explicit subtitle requirements survive routing without altering other intent."""

from copy import deepcopy

import pytest

from eval.tracing import Trace
from models.decision import DecisionModel
from models.query_builder import load_template
from models.router_rules import apply_subtitle_requirement
from retrieval.bm25 import BM25Search
from retrieval.bm25_core import BM25


QUESTION_EN = 'Find 3Cat programmes with Catalan audio and English subtitles lasting at most 30 minutes.'
QUESTION_DA = 'Find 3Cat-programmer med catalansk lyd og engelske undertekster på højst 30 minutter.'
RAW = 'call:search_db{audio_language:ca,max_duration_minutes:30,source:3cat}'


def router(raw=RAW, finetuned=True):
    model = DecisionModel.__new__(DecisionModel)
    model.finetuned = finetuned
    model.template = load_template()
    model._generate = lambda question: raw
    return model


@pytest.mark.parametrize('question', [QUESTION_EN, QUESTION_DA])
@pytest.mark.parametrize('finetuned', [True, False])
def test_missing_subtitle_is_restored_for_both_languages_and_routers(question, finetuned):
    model = router(finetuned=finetuned)
    trace = Trace(question)
    route = model.route(question, trace)
    assert route['query'] == ''
    assert route['filters'] == {'source': '3cat', 'audio_language': 'ca',
                               'max_duration_minutes': '30', 'subtitle_language': 'en'}
    data = trace.record['steps'][0]['data']
    assert data['overridden']
    assert data['router_parsed']['filters'].get('subtitle_language') is None
    assert data['subtitle_corrections'] == [{'field': 'subtitle_language', 'before': None, 'after': 'en',
        'reason': 'explicit_subtitle_requirement', 'evidence': ['English subtitles' if question == QUESTION_EN else 'engelske undertekster']}]


@pytest.mark.parametrize(('question', 'code'), [
    ('Find ARD programmes with German subtitles.', 'de'),
    ('Find ARD-programmer med tyske undertekster.', 'de'),
    ('Find programmes with subtitles in English.', 'en'),
    ('Vis programmer med undertekster på engelsk.', 'en'),
    ('Find programmes with French subtitles and German audio.', 'fr'),
    ('Vis programmer med spanske undertekster og dansk lyd.', 'es'),
    ('Find programmes with audio in Catalan and subtitles in English.', 'en'),
    ('Find programmes no longer than 30 minutes with English subtitles.', 'en'),
])
def test_supported_explicit_forms(question, code):
    decision = {'tool': 'search_db', 'query': 'wildlife', 'filters': {'audio_language': 'ca'}}
    changes = apply_subtitle_requirement(decision, question)
    assert changes[0]['after'] == code
    assert decision['filters'] == {'audio_language': 'ca', 'subtitle_language': code}
    assert decision['query'] == 'wildlife'


@pytest.mark.parametrize('question', [
    'Find programmes with Catalan audio.',
    'Which audio languages is Dream Scenario available in?',
    'Does Dream Scenario have English subtitles?',
    'Is Dream Scenario available with English subtitles?',
    'Hvilke undertekstsprog har Dream Scenario?',
    'Find programmes without English subtitles.',
    'Find programmer uden engelske undertekster.',
    'I do not want programmes with English subtitles.',
    "I don't want programmes with English subtitles.",
    'Find programmes with English subtitles if possible.',
    'Find helst programmer med engelske undertekster.',
    'Find programmes with English or German subtitles.',
    'Find programmes with English and German subtitles.',
    'Find programmes with English subtitles or German subtitles.',
    'Find programmes with English subtitles, or German audio.',
    'Find programmes with subtitles in English or German.',
    'Find programmes with subtitles in English and German.',
    'Find programmes with English subtitles that are not required.',
    'Find programmes about English subtitles.',
    'Find the film "With English Subtitles".',
    "Find the film 'With English Subtitles'.",
    'Find programmes with Finnish subtitles.',
])
def test_no_constraint_is_invented_for_unsupported_or_nonpositive_requests(question):
    decision = {'tool': 'search_db', 'query': 'unchanged', 'filters': {'source': 'ard'}}
    before = deepcopy(decision)
    assert apply_subtitle_requirement(decision, question) == []
    assert decision == before


def test_unquoted_model_title_is_not_mistaken_for_metadata():
    decision = {'tool': 'search_db', 'query': '', 'filters': {'title': 'With English Subtitles'}}
    assert apply_subtitle_requirement(decision, 'Find the film With English Subtitles.') == []
    assert decision['filters'] == {'title': 'With English Subtitles'}


def test_wrong_subtitle_value_is_corrected_without_deleting_an_audio_filter():
    decision = {'tool': 'search_db', 'query': '', 'filters': {'subtitle_language': 'ts', 'audio_language': 'de'}}
    assert apply_subtitle_requirement(decision, 'Find ARD-programmer med tyske undertekster.')[0]['before'] == 'ts'
    assert decision['filters'] == {'subtitle_language': 'de', 'audio_language': 'de'}
    assert apply_subtitle_requirement(decision, 'Find ARD-programmer med tyske undertekster.') == []


def test_direct_answer_is_not_forced_to_search():
    decision = {'tool': 'llm_answer'}
    assert apply_subtitle_requirement(decision, 'Explain the phrase "with English subtitles".') == []
    assert decision == {'tool': 'llm_answer'}


def test_search_filters_out_missing_or_wrong_subtitles_with_same_audio_and_duration():
    model = router()
    route = model.route(QUESTION_EN)
    good = {'uid': '3CAT:ok', 'source': '3cat', 'title': 'Good', 'audio_languages': ['ca'],
            'subtitle_languages': ['en'], 'duration': 1800}
    no_subs = dict(good, uid='3CAT:missing', subtitle_languages=[])
    wrong_subs = dict(good, uid='3CAT:wrong', subtitle_languages=['es'])
    too_long = dict(good, uid='3CAT:long', duration=1801)
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'3CAT': BM25([good, no_subs, wrong_subs, too_long])}
    filled = model.build_filled(route['query'], route['filters'])
    results = search.search(filled)
    assert [movie['uid'] for _, movie in results['3CAT']] == ['3CAT:ok']


def test_subtitle_correction_survives_execution_history(monkeypatch, tmp_path):
    from eval import executions
    from ui.pipeline import steps
    trace = Trace(QUESTION_EN)
    router().route(QUESTION_EN, trace)
    trace.finish()
    snapshot = executions.snapshot(QUESTION_EN, steps(trace.record, fields=executions.STEP_FIELDS),
                                   'complete', trace.record['timing']['total_seconds'])
    monkeypatch.setattr(executions, 'DATABASE', tmp_path / 'executions.sqlite3')
    executions.save_execution('subtitles', snapshot)
    stored = executions.load_execution('subtitles')
    route_step = stored['stages'][0]['steps'][0]
    assert route_step['data']['subtitle_corrections'][0]['after'] == 'en'
