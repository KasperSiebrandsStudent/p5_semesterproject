"""The chat page reads the graph's Trace the same way it reads a recorded demo run."""
from ui.pipeline import events, result, steps


RECORD = {
    'query': 'a funny movie about dogs',
    'steps': [
        {'step': 1, 'title': 'Route query', 'start': 0.0,
         'data': {'route': {'tool': 'search_db', 'query': 'funny dogs', 'filters': {}}}},
        {'step': 2, 'title': 'BM25 database search', 'start': 1.0, 'data': {'results_per_source': {'PSM1': 5}}},
        {'step': 3, 'title': 'Merge sources', 'start': 2.0,
         'data': {'merged': [{'uid': 'PSM1:7', 'title': 'Dog Days', 'rrf': 0.016}]}},
        {'step': 4, 'title': 'Write answer', 'start': 3.0, 'data': {'answer': '**Dog Days** [PSM1:7]'}},
        {'step': 5, 'title': 'Check citations', 'start': 9.0,
         'data': {'cited': ['PSM1:7'], 'invalid': [], 'uncited': []}},
    ],
    'timing': None,
}


def test_the_last_step_runs_until_the_trace_is_done():
    rows = steps(RECORD, done=False)
    assert [row['status'] for row in rows] == ['complete'] * 4 + ['running']
    assert rows[3]['seconds'] == 6.0
    finished = dict(RECORD, timing={'total_seconds': 9.5})
    assert steps(finished, done=True)[-1] == {'number': 5, 'label': 'Check citations',
                                              'status': 'complete', 'seconds': 0.5}


def test_every_step_gives_the_event_its_box_shows():
    found = {event['id']: event['data'] for event in events(RECORD)}
    assert found['original'] == {'question': 'a funny movie about dogs'}
    assert found['applied-route']['query'] == 'funny dogs'
    assert found['search-execution'] == {'results_per_source': {'PSM1': 5}}
    assert found['merged-candidates']['programmes'][0]['uid'] == 'PSM1:7'
    assert found['answer-output'] == {'characters': 21}
    assert found['citations']['cited'] == ['PSM1:7']


def test_a_string_route_from_another_node_is_not_an_event():
    record = {'query': 'hi', 'steps': [{'step': 1, 'title': 'Direct answer', 'start': 0.0,
                                        'data': {'route': 'llm_answer', 'answer': 'Hello'}}]}
    assert [event['id'] for event in events(record)] == ['original', 'answer-output']


def test_cited_records_come_first_in_the_answer():
    state = {'answer': 'x', 'route': {'tool': 'search_db'}, 'report': {'cited': ['PSM2:3']},
             'entries': [{'movie': {'uid': 'PSM1:1', 'title': 'A'}}, {'movie': {'uid': 'PSM2:3', 'title': 'B'}}]}
    out = result(state, dict(RECORD, timing={'total_seconds': 4.0}))
    assert [p['uid'] for p in out['programmes']] == ['PSM2:3', 'PSM1:1']
    assert out['programmes'][0]['source_psm'] == 'PSM2' and out['programmes'][0]['cited']
    assert out['timing'] == {'total_seconds': 4.0}
