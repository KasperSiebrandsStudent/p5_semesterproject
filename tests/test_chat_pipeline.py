"""Exercise the search and trace data used by the chat page."""
from datetime import datetime, timedelta, timezone
from functools import partial

from data.psm.live import GUIDE
from eval.tracing import Trace
from models.decision import DecisionModel
from models.query_builder import load_template, run_query
from orchestrator.graph import build_graph
from orchestrator.state import RECENT_CHAT_TURNS
from retrieval.bm25 import BM25Search, format_for_llm
from retrieval.bm25_core import BM25
from ui.pipeline import result, search_details, steps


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


def test_answer_context_formats_programme_durations_in_minutes():
    entries = [
        {'movie': {'uid': 'ARD:1', 'title': 'Film', 'duration': 5600}},
        {'movie': {'uid': 'ARD:2', 'title': 'Short', 'duration_s': 90}},
        {'movie': {'uid': 'ARD:3', 'title': 'Unknown Runtime'}},
    ]
    context = format_for_llm(entries)
    assert 'Duration: 93 minutes' in context
    assert 'Duration: 2 minutes' in context
    assert 'Duration: unknown' in context
    assert '5600' not in context


def test_answer_context_includes_available_episode_details_without_missing_field_list():
    entries = [
        {'movie': {'uid': 'ARD:1', 'title': 'Film', 'metadata_missing': ['season_number', 'episode_number']}},
        {'movie': {'uid': 'ARD:2', 'title': 'Series', 'season_number': 2, 'episode_number': 5}},
    ]
    context = format_for_llm(entries)
    assert 'Unavailable metadata:' not in context
    assert 'Season: 2' in context and 'Episode: 5' in context


def test_follow_up_routes_with_previous_programme_context(monkeypatch):
    history = [('I want to watch football tonight', 'There is football on Esport3.')]
    question = 'What about tomorrow?'
    resolved = 'What football can I watch tomorrow?'

    def resolve_follow_up(**kwargs):
        assert kwargs['history'] == history
        assert kwargs['user_input'] == question
        assert kwargs['quiet']
        return resolved

    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True

    def generate(query):
        assert query == resolved
        return 'call:search_db{query:football,live:tomorrow}'

    router._generate = generate
    monkeypatch.setattr('orchestrator.nodes.ask_llm', resolve_follow_up)
    monkeypatch.setattr(GUIDE, 'records', lambda _: [])
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'ARD': BM25([])}
    state = build_graph(search, router).invoke({
        'query': question, 'trace': Trace(question), 'history': history,
    })
    assert state['query'] == question
    assert state['route']['filters']['live'] == 'tomorrow'
    assert 'football' in state['keywords']


def test_follow_up_resolver_gets_full_recent_history_for_corrections_and_constraints(monkeypatch):
    history = [
        ('Find sports programmes on ARD tonight, in German, under 30 minutes',
         'Here are football programmes from ARD.'),
        ('I meant basketball', 'I will look for basketball programmes.'),
        ('also include documentaries', 'I will include documentaries too.'),
        ('and subtitles, please', 'Understood.'),
    ]
    question = 'but no age-restricted programmes'
    resolved = (
        'Find basketball sports programmes and documentaries on ARD tonight, '
        'in German, with subtitles, under 30 minutes, and without age restrictions'
    )

    def resolve_follow_up(**kwargs):
        assert kwargs['history'] == history
        assert kwargs['user_input'] == question
        return resolved

    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda query: (
        'call:search_db{query:<escape>basketball documentaries<escape>,'
        'source:ard,live:tonight,audio_language:de,subtitle_language:de,'
        'max_duration_minutes:30}'
    )
    monkeypatch.setattr('orchestrator.nodes.ask_llm', resolve_follow_up)
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'ARD': BM25([])}
    state = build_graph(search, router).invoke({
        'query': question, 'trace': Trace(question), 'history': history,
    })

    assert state['resolved_query'] == resolved
    assert state['route']['filters']['source'] == 'ard'
    assert state['route']['filters']['live'] == 'tonight'
    assert state['route']['filters']['max_duration_minutes'] == '30'


def test_watch_follow_up_uses_the_discussed_programme_without_inventing_a_link(monkeypatch):
    details = search_details({
        'explanation': {'tool': 'search_db'},
        'programmes': [
            {'uid': 'ARD:1', 'title': 'Dream Scenario', 'source': 'ARD'},
            {'uid': 'ARD:2', 'title': 'American Dream', 'source': 'ARD'},
        ],
    })
    history = [
        ('Find Dream Scenario', f'Dream Scenario was first. American Dream was second.\n\n{details}'),
        ('Why is American Dream not number one?', 'American Dream ranked behind Dream Scenario.'),
    ]
    question = 'okay, but i would like to watch that one, where can i watch it?'
    resolved = 'okay, but i would like to watch American Dream, where can i watch American Dream?'
    answer = 'American Dream [ARD:2] is listed by ARD, but the results provide no watch link.'

    def resolve_follow_up(**kwargs):
        raise AssertionError('The previous question and numbered cards identify the programme.')

    def generate(query):
        assert query == resolved
        return 'call:search_db{title:<escape>American Dream<escape>}'

    def answer_from_records(**kwargs):
        assert kwargs['user_input'] == resolved
        assert 'If it has no applicable link' in kwargs['system_prompt']
        assert 'Availability: unknown' in kwargs['db_output']
        assert 'Programme URL: not provided' in kwargs['db_output']
        return answer

    monkeypatch.setattr('orchestrator.nodes.ask_llm', resolve_follow_up)
    monkeypatch.setattr('retrieval.bm25.ask_llm', answer_from_records)
    monkeypatch.setattr('retrieval.bm25.score_answer', lambda *args, **kwargs: [])
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = generate
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'ARD': BM25([
        {'uid': 'ARD:1', 'title': 'Dream Scenario'},
        {'uid': 'ARD:2', 'title': 'American Dream'},
    ])}
    trace = Trace(question)
    state = build_graph(search, router).invoke({
        'query': question, 'trace': trace, 'history': history, 'viewer_country': 'DK',
    })
    assert state['route']['filters']['title'] == 'American Dream'
    assert state['answer'] == answer
    assert state['report']['cited'] == ['ARD:2']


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
    assert response['answer'].startswith("I couldn't find any programmes that match your request.")
    assert response['programmes'] == []


def test_older_turns_are_summarized_once_and_stay_available_to_followups(monkeypatch):
    from orchestrator import nodes

    class DirectRouter:
        def route(self, question, trace):
            trace.step('Route query')
            return {'tool': 'llm_answer'}

    original = ('Find the Barça–Còrdova match', 'Option 1 is on Esport3.')
    newer = [(f'Question {i}', f'Answer {i}') for i in range(RECENT_CHAT_TURNS + 1)]
    compactions = []
    followups = []

    def fake_llm(**kwargs):
        if kwargs['system_prompt'] == nodes.HISTORY_SUMMARY_PROMPT:
            compactions.append(kwargs)
            return 'Earlier topic: Barça–Còrdova on Esport3.'
        followups.append(kwargs)
        return kwargs['user_input']

    monkeypatch.setattr(nodes, 'ask_llm', fake_llm)
    monkeypatch.setattr(nodes, 'generate_llm_answer', lambda **kwargs: kwargs['history_summary'])
    graph = build_graph(None, DirectRouter())

    def ask(history, summary=''):
        question = 'Remind me about that match.'
        trace = Trace(question)
        state = graph.invoke({
            'query': question, 'trace': trace, 'history': history, 'history_summary': summary,
        })
        trace.finish()
        return result(state, trace.record)

    ask(newer[:RECENT_CHAT_TURNS])
    assert compactions == []
    assert followups[-1]['history'] == newer[:RECENT_CHAT_TURNS]

    first = ask([original, *newer[:RECENT_CHAT_TURNS]])
    assert compactions[0]['history'] == [original]
    assert followups[-1]['history'] == newer[:RECENT_CHAT_TURNS]
    assert first['history_summary'] == followups[-1]['history_summary'] == first['answer']

    second = ask(newer, first['history_summary'])
    assert compactions[1]['history'] == newer[:1]
    assert compactions[1]['history_summary'] == first['history_summary']
    assert followups[-1]['history'] == newer[1:]
    assert 'Barça–Còrdova' in second['history_summary']


def test_search_answer_receives_conversation_history(monkeypatch):
    from eval.tracing import Trace
    from retrieval import bm25 as retrieval_bm25

    history = [('I want to see sports', 'Here are football programmes.')]
    captured = {}

    def fake_ask_llm(**kwargs):
        captured.update(kwargs)
        return 'Here are basketball programmes.'

    monkeypatch.setattr(retrieval_bm25, 'ask_llm', fake_ask_llm)
    answer = retrieval_bm25.write_answer(
        'I meant basketball', 'Basketball programme records', Trace('I meant basketball'),
        history=history, history_summary='The user previously asked about Esport3.',
    )

    assert answer == 'Here are basketball programmes.'
    assert captured['history'] == history
    assert captured['history_summary'] == 'The user previously asked about Esport3.'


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

    def write_answer(query, context, trace, feedback, history=(), history_summary=''):
        assert 'starts 2026-11-18T21:00+01:00' in context
        assert '[ARD:live-2]' in context
        assert 'Earlier programme' not in context and 'Broadcast on ONE' not in context
        assert 'TV3' not in context
        trace.step('Write answer')
        return answer

    monkeypatch.setattr('orchestrator.nodes.write_answer', write_answer)
    monkeypatch.setattr('retrieval.bm25.score_answer', lambda *_, **__: [])
    question = 'what is live on das erste at 2100 hours?'
    trace = Trace(question)
    state = build_graph(search, router).invoke({'query': question, 'trace': trace})
    trace.finish()
    assert state['route']['filters'] == {'channel': 'Das Erste', 'live': '21:00'}
    assert result(state, trace.record)['answer'] == answer
    assert trace.record['steps'][-1]['data']['sources'][0]['file'] == 'programme guide'


def test_programme_title_finds_the_same_match_in_catalogue_and_guide(monkeypatch):
    title = 'Futbol sala – Barça‑Còrdova / Primera Divisió'
    replay = {'uid': '3CAT:1', 'title': 'Barça-Còrdova / Primera Divisió / J9'}
    other_round = dict(replay, uid='3CAT:2', title=replay['title'].replace('J9', 'J20'))
    guide = {'title': title + ' / J9', 'source': '3cat', 'channel': 'Esport3', 'live': True,
             'start_time': '2099-11-18T19:40:00Z', 'end_time': '2099-11-18T21:52:31Z'}
    monkeypatch.setattr(GUIDE, 'records', lambda source: [guide] if source == '3cat' else [])
    search = BM25Search.__new__(BM25Search)
    search.indexes = {'3CAT': BM25([replay, other_round]), 'ARD': BM25([])}
    queries = [
        (title + ' / J9', ['3CAT:1', '3CAT:live-1']),
        (title, ['3CAT:1', '3CAT:2', '3CAT:live-1']),
    ]
    for programme_title, expected in queries:
        ranked = search.search_rankings([], programme_title=programme_title)
        assert [movie['uid'] for _, movie in ranked['3CAT']['rrf']] == expected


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


def test_schedule_and_catalogue_question_variations():
    from models.output_errors import ModelOutputError
    import pytest
    router = DecisionModel.__new__(DecisionModel)
    router.model = 'fixture-router'
    router.template = load_template()
    cases = [
        ('What is on ARD right now?', 'call:llm_answer{}',
         'llm_answer', {}),
        ('What is on TV3 on 2026-11-20 at 20:15?', 'invalid output',
         'llm_answer', {}),
        ('Was läuft auf Das Erste morgen um 20 Uhr?', 'call:search_db{live:today}',
         'search_db', {'channel': 'Das Erste', 'live': 'tomorrow 20:00'}),
        ('Hvad sender de på TV3 i aften kl. 19?', 'call:search_db{live:now}',
         'search_db', {'channel': 'TV3', 'live': '19:00'}),
        ('What is on ARD on-demand with German audio?',
         'call:search_db{source:3cat,live:now,audio_language:de}',
         'search_db', {'source': 'ard', 'audio_language': 'de'}),
        ('¿Qué hay ahora?', 'call:search_db{live:now}',
         'search_db', {'live': 'now'}),
        ('Find live-action films with German audio',
         'call:search_db{query:films,channel:TV3,live:now,audio_language:de}',
         'search_db', {'audio_language': 'de'}),
        ('Què fan a TV3 demà a les 20h?', 'call:llm_answer{}',
         'llm_answer', {}),
        ('What is on the moon?', 'call:llm_answer{}', 'llm_answer', {}),
    ]
    router.finetuned = True
    for question, raw, tool, filters in cases:
        router._generate = lambda _, output=raw: output
        if raw == 'invalid output':
            with pytest.raises(ModelOutputError, match='invalid_router_output'):
                router.route(question)
            continue
        route = router.route(question)
        assert (route['tool'], route.get('filters', {})) == (tool, filters), (question, route)


def test_live_football_typo_searches_guide_metadata(monkeypatch):
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda _: 'call:search_db{query:sports,live:tonight}'
    route = router.route('I want to see footbal tonight')
    assert route['query'] == 'sports football'
    assert route['filters'] == {'live': 'tonight'}

    search = BM25Search.__new__(BM25Search)
    search.indexes = {'ARD': BM25([]), '3CAT': BM25([])}
    now = datetime(2026, 11, 19, 16, tzinfo=timezone.utc)
    airing = dict(live=True, start_time='2026-11-19T18:00:00Z', end_time='2026-11-19T20:00:00Z')
    guide = {
        'ard': [dict(airing, title='Tagesschau-Nachrichten', channel='tagesschau24',
                     description='Nachrichten über Sport und Fußball')],
        '3cat': [dict(airing, title='Esport Club', channel='Esport3', description='Notícies de futbol')],
    }
    monkeypatch.setattr(GUIDE, 'records', lambda source: guide[source])
    filled = router.build_filled(route['query'], route['filters'])
    hits = search._search_live(filled, 5, set(), now)
    assert [record['title'] for _, record in hits['ARD']] == ['Tagesschau-Nachrichten']
    assert [record['title'] for _, record in hits['3CAT']] == ['Esport Club']

    guide['ard'].append(dict(airing, title='Fußball: Team A gegen Team B', channel='Das Erste'))
    guide['3cat'].append(dict(airing, title='Futbol: Equip A - Equip B', channel='Esport3'))
    hits = search._search_live(filled, 5, set(), now)
    assert [record['title'] for _, record in hits['ARD']] == [
        'Fußball: Team A gegen Team B', 'Tagesschau-Nachrichten'
    ]
    assert [record['title'] for _, record in hits['3CAT']] == [
        'Futbol: Equip A - Equip B', 'Esport Club'
    ]


def test_mixed_nature_search_matches_catalan_and_german_live_guide(monkeypatch):
    now = datetime.now(timezone.utc)
    airing = dict(live=True, start_time=(now - timedelta(minutes=5)).isoformat(),
                  end_time=(now + timedelta(minutes=30)).isoformat())
    monkeypatch.setattr(GUIDE, 'records', lambda source: [
        dict(airing, channel='TV3', title='Natura salvatge'),
        dict(airing, channel='TV3', title='Un programa de cuina'),
    ] if source == '3cat' else [dict(airing, channel='Das Erste', title='Natur erleben')])
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'3CAT': BM25([]), 'ARD': BM25([])}
    results = search.search_rankings([({'mode': 'search'}, 'nature')], include_live=True)
    assert [movie['title'] for _, movie in results['3CAT']['rrf']] == ['Natura salvatge']
    assert [movie['title'] for _, movie in results['ARD']['rrf']] == ['Natur erleben']


def test_pronoun_only_router_query_keeps_named_subject():
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda _: 'call:search_db{query:<escape>him<escape>}'
    route = router.route('i am a big fan of messi, do we have some content about him?')
    assert route['query'] == 'messi'
    assert route['filters'] == {}
    other = router.route('show me programmes about Ada Lovelace and her')
    assert 'Ada Lovelace' in other['query']


def test_every_trace_step_has_a_box_in_the_flowchart_and_a_stage():
    import re
    from pathlib import Path
    from eval.executions import STAGE_FOR_STEP

    code = ''.join(path.read_text() for folder in ('orchestrator', 'models', 'retrieval')
                   for path in Path(folder).glob('*.py'))
    labels = set(re.findall(r'\.step\("([^"]+)"\)', code))
    flowchart = Path('ui/static/flowchart.js').read_text()
    assert [label for label in labels if f"'{label}':" not in flowchart] == []
    assert [label for label in labels if label not in STAGE_FOR_STEP] == []


def one_pass_graph(monkeypatch, programmes):
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router.finetuned = True
    router._generate = lambda query: 'call:search_db{query:<escape>xyzzy<escape>}'
    monkeypatch.setattr('retrieval.bm25.ask_llm', lambda **kwargs: 'Watch **Usedom** [ARD:1].')
    monkeypatch.setattr('orchestrator.nodes.semantic_faithfulness', lambda *args: [])
    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'ARD': BM25(programmes)}
    return build_graph(search, router)


def test_a_question_is_searched_once_without_a_loop(monkeypatch):
    # no programme matches "xyzzy": the graph says so and ends, it does not search again
    graph = one_pass_graph(monkeypatch, [{'uid': 'ARD:1', 'title': 'Usedom'}])
    trace = Trace('a crime film from the island')
    graph.invoke({'query': 'a crime film from the island', 'trace': trace})
    titles = [step['title'] for step in trace.record['steps']]
    assert titles.count('Search database') == 1
    assert titles[-1] == 'No matching programmes'


def test_thoughts_follow_the_steps_that_have_finished():
    from ui.pipeline import thoughts

    record = {'query': 'a short German crime film', 'timing': None, 'steps': [
        {'title': 'Understand intent', 'data': {'route': 'search'}},
        {'title': 'Route query', 'data': {'route': {'tool': 'search_db', 'query': 'crime',
                                                    'filters': {'audio_language': 'de', 'max_duration_minutes': 30}}}},
    ]}
    lines = thoughts(record)
    assert [line['kind'] for line in lines] == ['understood']
    assert lines[0]['text'] == 'I understood that you are looking for "crime", with these wishes:'
    assert lines[0]['chips'] == ['German audio', 'at most 30 min']

    record['steps'] += [
        {'title': 'Search database', 'data': {'plan': {'providers': ['ard', '3cat'], 'methods': ['BM25', 'Dense retrieval']}}},
        {'title': 'BM25 database search', 'data': {
            'filter_funnel': {'total': 120, 'matched': 8, 'steps': [
                {'field': 'audio_language', 'wanted': 'German audio'},
                {'field': 'max_duration_minutes', 'wanted': 'at most 30 min'}]},
            'branch_ranks': {'a': {'bm25': 1, 'dense': 2}, 'b': {'dense': 1}}}},
        {'title': 'Merge sources', 'data': {'merged': [{'uid': 'a'}, {'uid': 'b'}],
                                            'below_relevance': [{'uid': 'c'}]}},
        {'title': 'Write answer', 'data': {}},
        {'title': 'Check citations', 'data': {'cited': ['a'], 'invalid': []}},
    ]
    texts = [line['text'] for line in thoughts(record)]
    assert texts == [
        'I understood that you are looking for "crime", with these wishes:',
        'I searched ARD and 3Cat in two ways: for your exact words, and for programmes about the same thing in other words',
        'I kept only programmes with German audio and at most 30 min: 8 of 120 fit',
        'I picked the 2 programmes that fit best: 1 contains your words and is about your topic and '
        '1 is about your topic but uses other words. I left out 1 more that was too far from what you asked',
        'I am writing an answer about those 2 programmes',
        'I double-checked that the programme I mention really came from the search',
    ]


def test_thoughts_of_a_direct_answer_say_no_search_was_needed():
    from ui.pipeline import thoughts

    record = {'steps': [{'title': 'Route query', 'data': {'route': {'tool': 'llm_answer'}}}]}
    assert [line['kind'] for line in thoughts(record)] == ['understood']
    assert thoughts({'steps': []}) == []


SEARCH_RESULT = {
    'explanation': {'tool': 'search_db', 'text': 'crime usedom', 'searched': ['ARD'],
                    'constraints': [{'field': 'max_duration_minutes', 'wanted': 'at most 100 min'}],
                    'funnel': {'total': 50, 'matched': 42, 'relax': [{'wanted': 'at most 100 min', 'would_match': 8}]}},
    'story': {
        'search': {'text': 'crime usedom', 'sources': ['ARD'], 'methods': ['BM25', 'Dense retrieval']},
        'filter': {'before': [{'title': 'Long Crime', 'kept': False,
                               'fails': [{'wanted': 'at most 100 min', 'actual': '120 min'}]}]},
        'sort': {'rows': [{'uid': 'ARD:1', 'title': 'Nikita', 'bm25': None, 'dense': 1},
                          {'uid': 'ARD:2', 'title': 'Der Usedom-Krimi', 'bm25': 1, 'dense': 3},
                          {'uid': 'ARD:3', 'title': 'Frau ohne Namen', 'bm25': None, 'dense': 2}],
                 'dropped': [{'uid': 'ARD:9', 'title': 'Near Miss', 'bm25': 4, 'dense': None}]},
    },
    'programmes': [
        {'uid': 'ARD:1', 'title': 'Nikita', 'source': 'ARD', 'why': {'dense': 1, 'words': []}},
        {'uid': 'ARD:2', 'title': 'Der Usedom-Krimi', 'source': 'ARD',
         'why': {'bm25': 1, 'dense': 3, 'words': [{'label': 'title', 'words': ['usedom']}]}},
    ],
}


def test_search_details_give_the_llm_the_order_the_user_saw_and_why():
    from ui.pipeline import search_details

    text = search_details(SEARCH_RESULT, merged=[{'uid': 'ARD:2', 'cosine': 0.612, 'rank_in_source': 2}])
    assert 'Searched ARD for "crime usedom" in two ways' in text
    assert 'Of 50 programmes, 42 met all of them; without "at most 100 min", 8 more would match.' in text
    assert '1. Nikita (ARD): not in the exact-word top list; meaning search #1' in text
    assert ('2. Der Usedom-Krimi (ARD): exact-word search #1; meaning search #3; contains usedom in the title; '
            'meaning similarity to the question 0.61; #2 in its broadcaster\'s list') in text
    assert '- Frau ohne Namen (?): not in the exact-word top list; meaning search #2' in text  # found, not mentioned
    assert '- Long Crime: not at most 100 min (it is 120 min)' in text
    assert '- Near Miss (?): exact-word search #4' in text


def test_search_details_only_for_answers_that_searched():
    from ui.pipeline import search_details

    assert search_details({'explanation': {'tool': 'llm_answer'}}) is None
    assert search_details({}) is None


def test_earlier_search_details_become_part_of_that_reply_in_the_history(monkeypatch):
    import threading
    from ui.pipeline import Jobs

    jobs = Jobs.__new__(Jobs)
    jobs.jobs, jobs.busy, jobs.jobs_lock = {}, threading.Lock(), threading.Lock()
    monkeypatch.setattr(threading.Thread, 'start', lambda self: None)  # do not run the graph
    identifier = jobs.start('why is number 2 not first?',
                            history=[['crime from Usedom', 'Here are two.', 'DETAILS'], ['hi', 'Hello!']])
    assert jobs.jobs[identifier]['history'] == [('crime from Usedom', 'Here are two.\n\nDETAILS'), ('hi', 'Hello!')]


def test_chat_accepts_two_jobs_and_reuses_a_finished_slot(monkeypatch):
    from types import SimpleNamespace

    from data.psm.live import GUIDE
    from ui import pipeline

    scheduled = []
    monkeypatch.setattr(pipeline.threading.Thread, 'start', lambda thread: scheduled.append(thread))
    monkeypatch.setattr(pipeline, 'start_llm', lambda: None)
    monkeypatch.setattr(pipeline, 'BM25Search', lambda: None)
    monkeypatch.setattr(pipeline, 'load_decision_model', lambda: SimpleNamespace(model='fallback-router'))
    monkeypatch.setattr(pipeline, 'build_graph', lambda *_: SimpleNamespace(invoke=lambda _: {}))
    monkeypatch.setattr(pipeline, 'save_execution', lambda *_: None)
    monkeypatch.setattr(GUIDE, 'start', lambda: None)

    jobs = pipeline.Jobs()
    assert jobs.models == {'route': 'fallback-router', 'answer': pipeline.ANSWER_MODEL}
    first = jobs.start('First question')
    second = jobs.start('Second question')
    assert first and second and first != second
    assert jobs.start('Third question') is None

    scheduled[0].run()
    assert jobs.jobs[first]['finished']
    assert not jobs.jobs[second].get('finished')
    assert jobs.start('Third question')
