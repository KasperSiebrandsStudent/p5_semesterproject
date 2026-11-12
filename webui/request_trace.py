"""Public request data from actual pipeline boundaries, never raw model reasoning."""
from copy import deepcopy
from functools import wraps
from inspect import signature


def observed_answer_call(call, emit, active):
    """Record application input to the answer model, excluding system prompt/thoughts."""
    parameters = signature(call)
    @wraps(call)
    def observed(*args, **kwargs):
        if active():
            values = parameters.bind(*args, **kwargs).arguments
            context = values.get('db_output')
            emit(answer_request={'question': values.get('user_input'),
                                 'rewritten_query': values.get('llm_rewrite'),
                                 'programme_context': context,
                                 'context_characters': len(context) if context else 0})
        return call(*args, **kwargs)
    return observed


def filled_request(filled):
    """Describe the fields handed to search without exporting XML objects."""
    query, filters = [], {}
    for spec, value in filled:
        if spec.tag == 'query' or spec.get('mode') == 'search':
            query.append(value)
        else:
            filters[spec.tag] = value
    return {'query': ' '.join(query), 'filters': filters}


class ObservedBackend:
    """Observe calls without changing requests, ranks, timing steps or fingerprints."""
    def __init__(self, backend, emit):
        self.backend, self.emit = backend, emit
        if hasattr(backend, 'encoder'):
            backend.encoder = ObservedEncoder(backend.encoder, emit)

    def __getattr__(self, name):
        return getattr(self.backend, name)

    def search(self, filled, limit_per_source=5):
        self.emit(database_request={**filled_request(filled), 'limit_per_source': limit_per_source})
        results = self.backend.search(filled, limit_per_source)
        actual = getattr(self.backend, 'last_query', None) or {'retrieval_mode': 'bm25'}
        self.emit(search_execution={
            k: deepcopy(actual[k]) for k in ('retrieval_mode', 'collection', 'source_release') if k in actual
        }, retrieved_counts={source: len(hits) for source, hits in results.items()})
        return results


class ObservedEncoder:
    def __init__(self, encoder, emit):
        self.encoder, self.emit = encoder, emit

    def encode(self, texts):
        # These are the exact strings supplied by the hybrid search, after its trimming.
        self.emit(embedding_input={'texts': list(texts)})
        return self.encoder.encode(texts)

    def __getattr__(self, name):
        return getattr(self.encoder, name)


def public_trace(record):
    """Explicit allowlist: no router_raw, prompts, credentials, vectors or model thoughts."""
    events = [{'id': 'original', 'label': 'Original question', 'step': None,
               'at_seconds': 0, 'status': 'complete', 'data': {'question': record.get('query', '')}}]
    steps = record.get('steps', [])
    for i, step in enumerate(steps):
        data = step.get('data', {})
        status = 'complete' if record.get('timing') or i + 1 < len(steps) else 'running'

        def event(identifier, label, values):
            events.append({'id': identifier, 'label': label, 'step': step['step'],
                           'at_seconds': step['start'], 'status': status, 'data': deepcopy(values)})

        if 'router_model_call' in data:
            event('router-proposal', 'Router proposal', {'parsed_call': data['router_model_call'],
                                                       'parsed': data.get('parsed')})
        route = data.get('route')
        if isinstance(route, dict) or 'route_query' in data:
            applied = route if isinstance(route, dict) else {
                'tool': route, 'query': data.get('route_query'), 'filters': data.get('route_filters')}
            event('applied-route', 'Applied route', {
                'tool': applied.get('tool'), 'query': applied.get('query'),
                'filters': applied.get('filters') or {}, 'fallback_override': data.get('overridden', False)})
        if 'database_request' in data:
            event('database-request', 'Database search request', data['database_request'])
        if 'embedding_input' in data:
            event('embedding-input', 'Query embedding input', data['embedding_input'])
        if 'search_execution' in data:
            event('search-execution', 'Executed retrieval', {
                **data['search_execution'], 'results_per_source': data.get('retrieved_counts', {})})
        if 'merged' in data:
            event('merged-candidates', 'Candidates sent forward', {'programmes': [
                {'uid': row['uid'], 'title': row.get('title')} for row in data['merged']]})
        if 'answer_request' in data:
            event('answer-input', 'Answer generation input', data['answer_request'])
        if 'answer_language_policy' in data:
            policy = data['answer_language_policy']
            event('answer-language', 'Answer language', {k: policy.get(k) for k in (
                'input_language', 'answer_language', 'source', 'detector_score')})
        if 'answer' in data and step['title'] in ('Write answer', 'Direct answer'):
            event('answer-output', 'Generated answer', {'characters': len(data['answer'])})
        if 'cited' in data:
            event('citations', 'Citation checks', {k: data.get(k) for k in ('cited', 'invalid', 'uncited')})
        if 'result' in data and data['result'] in ('no hits', 'invalid search'):
            event('search-stop', 'Search outcome', {'result': data['result'], 'error': data.get('error')})
    return {'schema_version': 1, 'events': events}
