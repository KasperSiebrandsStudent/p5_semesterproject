"""The chat page gets the steps of the graph's Trace with the data each box shows."""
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
