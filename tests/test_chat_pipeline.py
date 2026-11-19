"""Exercise the search and trace data used by the chat page."""
from datetime import datetime, timedelta, timezone
from functools import partial

from data.psm.live import GUIDE
from eval.tracing import Trace
from models.decision import DecisionModel
from models.query_builder import load_template, run_query
from orchestrator.graph import build_graph
from retrieval.bm25 import BM25Search
from retrieval.bm25_core import BM25
from ui.pipeline import result, steps


RECORD = {
    'query': 'a crime film from Usedom',
    'steps': [
        {'step': 1, 'title': 'Route query', 'start': 0.0,
         'data': {'route': {'tool': 'search_db', 'query': 'crime usedom', 'filters': {}}, 'router_raw': 'long text'}},
        {'step': 2, 'title': 'BM25 database search', 'start': 1.0, 'data': {'results_per_source': {'ARD': 5}}},
        {'step': 3, 'title': 'Write answer', 'start': 3.0, 'data': {'answer': '**Wunschkind** [ARD:18]'}},
    ],
    'timing': None,
}


def test_the_last_step_runs_until_the_trace_is_done():
    rows = steps(RECORD)
    assert [row['seconds'] for row in rows] == [1.0, 2.0, None]
    finished = dict(RECORD, timing={'total_seconds': 9.5})
    assert steps(finished)[-1]['seconds'] == 6.5


def test_each_step_only_sends_what_the_flowchart_shows():
    rows = steps(RECORD)
    assert rows[0]['data'] == {'route': {'tool': 'search_db', 'query': 'crime usedom', 'filters': {}}}
    assert rows[1] == {'label': 'BM25 database search', 'seconds': 2.0, 'data': {'results_per_source': {'ARD': 5}}}


def test_only_the_cited_programmes_become_cards():
    state = {'answer': 'x', 'report': {'cited': ['ARD:18']},
             'entries': [{'movie': {'uid': '3CAT:1', 'title': 'T1xC1'}},
                         {'movie': {'uid': 'ARD:18', 'title': 'Wunschkind', 'duration': 5346, 'audio_languages': ['de']}}]}
    out = result(state, dict(RECORD, timing={'total_seconds': 4.0}))
    assert [p['uid'] for p in out['programmes']] == ['ARD:18']
    assert out['programmes'][0]['source'] == 'ARD' and out['programmes'][0]['duration'] == 5346
    assert out['total_seconds'] == 4.0


def test_catalogue_filter_search_accepts_programmes_without_ratings():
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    films = [
        {'uid': 'ARD:1', 'title': 'Short film', 'audio_languages': ['de'], 'duration': 1800},
        {'uid': 'ARD:2', 'title': 'Long film', 'audio_languages': ['de'], 'duration': 1801},
        {'uid': 'ARD:3', 'title': 'English film', 'audio_languages': ['en'], 'duration': 1200},
    ]
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'ARD': BM25(films), '3CAT': BM25([dict(films[0], uid='3CAT:1')])}
    filled = router.build_filled('', {'source': 'ard', 'audio_language': 'de', 'max_duration_minutes': '30'})
    assert search.search(filled) == {'ARD': [(0.0, films[0])], '3CAT': []}
    assert not any(search.search(router.build_filled('', {'rating': '3'})).values())


def test_smoke_genre_search_can_match_a_programme_description():
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    film = {'title': 'Tatort', 'genres': 'Filme', 'description': 'A crime investigation.'}
    filled = router.build_filled('', {'genres': 'crime film'})
    assert filled[0][0].get('mode') == 'search'
    assert [movie for _, movie in run_query(BM25([film]), filled)] == [film]


def test_empty_catalogue_search_returns_an_answer():
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda _: 'call:search_db{source:ard,audio_language:de,max_duration_minutes:30}'
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'ARD': BM25([])}
    question = 'Programmes from ARD with German audio, at most 30 minutes'
    trace = Trace(question)
    state = build_graph(search, router).invoke({'query': question, 'trace': trace})
    trace.finish()
    response = result(state, trace.record)
    assert response['answer'] == "I couldn't find any programmes that match your request."
    assert response['programmes'] == []


def test_live_answer_survives_summary_and_uses_the_requested_channel_and_time(monkeypatch):
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda _: 'call:search_db{live:2100}'
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'ARD': BM25([]), '3CAT': BM25([])}
    now = datetime(2026, 11, 18, 18, tzinfo=timezone.utc)
    monkeypatch.setattr(search, '_search_live', partial(search._search_live, now=now))
    evening = dict(title='Evening programme', channel='Das Erste', source='ard', live=True,
                   start_time='2026-11-18T20:00:00Z', end_time='2026-11-18T21:00:00Z')
    guide = {
        'ard': [dict(evening, title='Earlier programme', start_time='2026-11-18T18:00:00Z',
                     end_time='2026-11-18T19:00:00Z'), evening, dict(evening, channel='ONE')],
        '3cat': [dict(evening, channel='TV3', source='3cat')],
    }
    monkeypatch.setattr(GUIDE, 'records', lambda source: guide[source])
    answer = 'Evening programme [ARD:live-2] is on Das Erste at 21:00.'

    def write_answer(query, context, trace, feedback):
        assert 'starts 2026-11-18T21:00+01:00' in context
        assert '[ARD:live-2]' in context
        assert 'Earlier programme' not in context and 'Broadcast on ONE' not in context
        assert 'TV3' not in context
        trace.step('Write answer')
        return answer

    monkeypatch.setattr('orchestrator.nodes.write_answer', write_answer)
    monkeypatch.setattr('retrieval.bm25.score_answer', lambda *_: [])
    question = 'what is live on das erste at 2100 hours?'
    trace = Trace(question)
    state = build_graph(search, router).invoke({'query': question, 'trace': trace})
    trace.finish()
    assert state['route']['filters'] == {'channel': 'Das Erste', 'live': '21:00'}
    assert result(state, trace.record)['answer'] == answer
    assert trace.record['steps'][-1]['data']['sources'][0]['file'] == 'programme guide'


def test_watch_followups_find_the_same_match_in_catalogue_and_guide(monkeypatch):
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda _: 'call:search_db{channel:Futbol,live:now,query:Barça}'
    title = 'Futbol sala – Barça‑Còrdova / Primera Divisió'
    replay = {'uid': '3CAT:1', 'title': 'Barça-Còrdova / Primera Divisió / J9'}
    other_round = dict(replay, uid='3CAT:2', title=replay['title'].replace('J9', 'J20'))
    guide = {'title': title + ' / J9', 'source': '3cat', 'channel': 'Esport3', 'live': True,
             'start_time': '2099-11-18T19:40:00Z', 'end_time': '2099-11-18T21:52:31Z'}
    monkeypatch.setattr(GUIDE, 'records', lambda source: [guide] if source == '3cat' else [])
    search = BM25Search.__new__(BM25Search)
    search.indexes = {'3CAT': BM25([replay, other_round]), 'ARD': BM25([])}
    queries = [
        ('when or where can i watch ' + title + ' / J9', ['3CAT:1', '3CAT:live-1']),
        ('where can i watch ' + title + ' / J9', ['3CAT:1', '3CAT:live-1']),
        ('i would like ot watch ' + title, ['3CAT:1', '3CAT:2', '3CAT:live-1']),
    ]
    for question, expected in queries:
        route = router.route(question)
        assert route['filters'] == {'title': route['programme_title']}
        ranked = search.search_rankings([], programme_title=route['programme_title'])
        assert [movie['uid'] for _, movie in ranked['3CAT']['rrf']] == expected
    assert 'matchday 9' in router.route('what is live on j9?')['answer']


def test_mixed_sports_search_returns_live_sports_and_catalogue_matches(monkeypatch):
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda _: 'call:search_db{live:live,query:sports}'
    route = router.route('sports, could be live or on demand')
    now = datetime.now(timezone.utc)
    airing = dict(channel='Esport3', live=True, start_time=(now - timedelta(minutes=5)).isoformat(),
                  end_time=(now + timedelta(minutes=30)).isoformat())
    monkeypatch.setattr(GUIDE, 'records', lambda _: [
        dict(airing, title='Futbol sala'), dict(airing, title='A cooking show'),
    ])
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'3CAT': BM25([{'uid': '3CAT:1', 'title': 'Sports highlights'}])}
    filled = router.build_filled(route['query'], route['filters'])
    ranked = search.search_rankings(filled, include_live=route['include_live'])
    assert {movie['title'] for _, movie in ranked['3CAT']['rrf']} == {'Sports highlights', 'Futbol sala'}


def test_live_question_recovers_exact_time_and_discards_generic_channel(monkeypatch):
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda _: 'call:search_db{query:sports,channel:channel,live:tonight}'
    question = 'I want to watch sports, what channel is it live tonight at 7?'
    route = router.route(question)
    assert route['filters'] == {'live': '19:00'}

    search = BM25Search.__new__(BM25Search)
    search.indexes = {'ARD': BM25([]), '3CAT': BM25([])}
    now = datetime(2026, 11, 18, 12, tzinfo=timezone.utc)
    sports = dict(title='Sports', channel='Das Erste', live=True,
                  start_time='2026-11-18T18:00:00Z', end_time='2026-11-18T19:00:00Z')
    later = dict(sports, title='Later sports', start_time='2026-11-18T19:00:00Z',
                 end_time='2026-11-18T20:00:00Z')
    monkeypatch.setattr(GUIDE, 'records', lambda source: [sports, later] if source == 'ard' else [])
    hits = search._search_live(router.build_filled(route['query'], route['filters']), 5, set(), now)
    assert [record['title'] for _, record in hits['ARD']] == ['Sports']


def test_schedule_scope_preserves_tomorrow_and_removes_an_unmentioned_source():
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda _: 'call:search_db{source:3cat,channel:TV3,live:today}'
    route = router.route('What is on Das Erste tomorrow at 8pm?')
    assert route['filters'] == {'channel': 'Das Erste', 'live': 'tomorrow 20:00'}


def test_invalid_guide_dates_do_not_match_the_current_airing():
    from models.query_builder import live_window, on_air

    now = datetime(2026, 11, 18, 18, tzinfo=timezone.utc)
    record = dict(live=True, start_time='2026-11-18T17:00:00Z', end_time='2026-11-18T19:00:00Z')
    for value in ('2026-02-30', '25:00', 'unknown'):
        assert live_window(value, now) is None
        assert not on_air(record, value, now)
    assert live_window('tomorrow 20:00', now)[0] == datetime(2026, 11, 19, 19, tzinfo=timezone.utc)
