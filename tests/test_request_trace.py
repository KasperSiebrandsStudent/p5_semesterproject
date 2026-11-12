from copy import deepcopy
from xml.etree.ElementTree import Element

from webui.request_trace import ObservedBackend, observed_answer_call, public_trace
from webui.progress import Progress


def test_trace_keeps_proposal_applied_route_and_actual_request_distinct():
    record = {'query': 'Vis ARD med tysk lyd', 'timing': None, 'steps': [
        {'step': 1, 'title': 'Route query', 'start': 0.0, 'data': {
            'router_raw': 'private internal output',
            'router_model_call': {'tool': 'search_db', 'query': 'German', 'filters': {}},
            'route': {'tool': 'search_db', 'query': '', 'filters': {'audio_language': 'de', 'source': 'ard'}},
            'parsed': True}},
        {'step': 2, 'title': 'BM25 database search', 'start': .2, 'data': {
            'database_request': {'query': '', 'filters': {'audio_language': 'de', 'source': 'ard'}},
            'search_execution': {'retrieval_mode': 'bm25-filter-only'},
            'retrieved_counts': {'ard': 5}, 'vector': [1, 2], 'api_key': 'secret'}}]}
    result = public_trace(record)
    events = {e['id']: e for e in result['events']}
    assert events['router-proposal']['data']['parsed_call']['query'] == 'German'
    assert events['applied-route']['data']['query'] == ''
    assert events['database-request']['data']['filters']['audio_language'] == 'de'
    assert events['search-execution']['data']['retrieval_mode'] == 'bm25-filter-only'
    assert 'embedding-input' not in events
    assert all(value not in str(result) for value in ('private internal output', 'secret', 'vector'))
    record['steps'][0]['data']['route']['filters']['source'] = '3cat'
    assert events['applied-route']['data']['filters']['source'] == 'ard'


def test_observer_captures_exact_encoder_input_without_changing_search():
    emissions = []
    vector = [[1., 2.]]
    filled = [(Element('query', mode='search'), '  natur  '),
              (Element('source', mode='equals'), 'ard')]
    expected = {'ard': [(3., {'uid': '1'})]}

    class Encoder:
        def encode(self, texts):
            assert texts == ['natur']
            return vector

    class Backend:
        encoder = Encoder()
        last_query = {'retrieval_mode': 'qdrant-hybrid', 'collection': 'pinned', 'secret': 'not public'}
        def search(self, actual, limit):
            assert actual is filled
            assert limit == 7
            assert self.encoder.encode([actual[0][1].strip()]) is vector
            return expected

    backend = ObservedBackend(Backend(), lambda **data: emissions.append(data))
    assert backend.search(filled, 7) is expected
    assert emissions[0]['database_request']['query'] == '  natur  '
    assert emissions[1]['embedding_input']['texts'] == ['natur']
    assert emissions[2]['search_execution'] == {'retrieval_mode': 'qdrant-hybrid', 'collection': 'pinned'}
    assert emissions[2]['retrieved_counts'] == {'ard': 1}


def test_failed_search_leaves_the_actual_request_visible():
    import pytest
    emissions = []
    class Backend:
        def search(self, filled, limit):
            raise ValueError('invalid filter')
    observed = ObservedBackend(Backend(), lambda **data: emissions.append(data))
    with pytest.raises(ValueError, match='invalid filter'):
        observed.search([(Element('query', mode='search'), 'natur')])
    assert len(emissions) == 1
    assert emissions[0]['database_request']['query'] == 'natur'


def test_progress_and_completed_result_project_the_same_request_trace():
    values = []
    progress = Progress(lambda data: values.append(deepcopy(data)), clock=lambda: 100)
    record = {'query': 'Original input', 'steps': [], 'timing': None}
    progress.update(record)
    assert values[-1]['request_trace']['events'][0]['data']['question'] == 'Original input'
    record['steps'] = [{'step': 1, 'title': 'Direct answer', 'start': 0, 'data': {
        'answer_language_policy': {'input_language': 'da', 'answer_language': 'da', 'source': 'fallback'},
        'answer': 'Et svar', 'reasoning': 'not public'}}]
    record['timing'] = {'steps': [{'seconds': 2}]}
    progress.update(record)
    assert values[-1]['request_trace'] == public_trace(record)
    assert all(e['status'] == 'complete' for e in values[-1]['request_trace']['events'])
    assert 'not public' not in str(values[-1])


def test_router_proposal_is_snapshotted_before_filter_rules(monkeypatch):
    from eval.tracing import Trace
    import models.decision as module
    model = module.DecisionModel.__new__(module.DecisionModel)
    model._generate = lambda query: 'unused'
    model._parse = lambda raw: {'tool': 'search_db', 'query': 'natur', 'filters': {}}
    monkeypatch.setattr(module, 'catalog_format', lambda: 'psm-jsonl')
    def mutate(decision, query):
        decision['filters']['source'] = 'ard'
        decision['query'] = 'Natur'
        return decision
    monkeypatch.setattr(module, '_apply_psm_rules', mutate)
    trace = Trace('natur fra ARD')
    result = model.route('natur fra ARD', trace)
    assert result['filters'] == {'source': 'ard'}
    original = trace.record['steps'][0]['data']['router_model_call']
    assert original == {'tool': 'search_db', 'query': 'natur', 'filters': {}}


def test_answer_observer_records_actual_short_reference_context_not_system_prompt():
    emissions, calls = [], []
    def model(system_prompt, user_input, llm_rewrite=None, db_output=None, quiet=False):
        calls.append((system_prompt, user_input, llm_rewrite, db_output, quiet))
        return 'Answer'
    active = [True]
    observed = observed_answer_call(model, lambda **data: emissions.append(data), lambda: active[0])
    assert observed('private system prompt', 'Original question', db_output='- [P1] public record', quiet=True) == 'Answer'
    assert calls[0] == ('private system prompt', 'Original question', None, '- [P1] public record', True)
    assert emissions[0]['answer_request'] == {'question': 'Original question', 'rewritten_query': None,
        'programme_context': '- [P1] public record', 'context_characters': 20}
    assert 'private system prompt' not in str(emissions)
    active[0] = False
    observed('another prompt', 'Fact check')
    assert len(calls) == 2 and len(emissions) == 1
