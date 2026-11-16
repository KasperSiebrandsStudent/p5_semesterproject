"""Runs the questions from the chat page through the orchestrator graph.

The models and the indexes are loaded once when the server starts. One
question runs at a time, and the page asks for its state every 400 ms.
"""
import threading
import time
from uuid import uuid4

from eval.tracing import Trace
from models.decision import load_decision_model
from models.generation import start_llm
from orchestrator.graph import build_graph
from retrieval.bm25 import BM25Search


class Jobs:
    def __init__(self):
        start_llm()
        self.graph = build_graph(BM25Search(), load_decision_model())
        self.jobs = {}
        self.busy = threading.Lock()

    def start(self, question):
        """Start a question in the background, or return None if one is running."""
        if not self.busy.acquire(blocking=False):
            return None
        identifier = uuid4().hex
        trace = Trace(question)
        self.jobs[identifier] = {'trace': trace, 'state': None, 'error': None, 'started': time.time()}
        threading.Thread(target=self.run, args=(identifier,), daemon=True).start()
        return identifier

    def run(self, identifier):
        job = self.jobs[identifier]
        try:
            job['state'] = self.graph.invoke({'query': job['trace'].record['query'], 'trace': job['trace']})
        except Exception as error:
            print(f'The question failed: {error!r}', flush=True)
            job['error'] = 'The question could not be answered. See the server log.'
        finally:
            job['trace'].finish()
            self.busy.release()

    def get(self, identifier):
        """The state of a question in the same shape as the recorded demo (ui/demo.py)."""
        job = self.jobs.get(identifier)
        if job is None:
            return None
        record = job['trace'].record
        done = record['timing'] is not None
        state = {'status': 'running', 'elapsed': round(time.time() - job['started'], 2),
                 'steps': steps(record, done), 'request_trace': {'events': events(record)}}
        if job['error']:
            state.update(status='error', error=job['error'])
        elif done:
            state.update(status='complete', result=result(job['state'], record))
        elif record.get('streamed_answer'):
            state['result'] = {'question': record['query'],
                               'answer': record['streamed_answer'],
                               'programmes': []}
        return state


def steps(record, done):
    """The trace steps with their status and time, the last one runs until the trace is done."""
    rows = []
    for i, step in enumerate(record['steps']):
        if i + 1 < len(record['steps']):
            seconds = record['steps'][i + 1]['start'] - step['start']
        elif done:
            seconds = record['timing']['total_seconds'] - step['start']
        else:
            seconds = None
        rows.append({'number': step['step'], 'label': step['title'],
                     'status': 'running' if seconds is None else 'complete',
                     'seconds': None if seconds is None else round(seconds, 2)})
    return rows


def events(record):
    """What each step produced, read from the data the nodes add to the trace."""
    found = [{'id': 'original', 'data': {'question': record['query']}}]
    for step in record['steps']:
        data = step['data']
        if 'route' in data and isinstance(data['route'], dict):
            route = data['route']
            found.append({'id': 'applied-route', 'data': {
                'tool': route.get('tool'), 'query': route.get('query'), 'filters': route.get('filters') or {}}})
        if 'results_per_source' in data and step['title'] == 'BM25 database search':
            found.append({'id': 'search-execution', 'data': {'results_per_source': data['results_per_source']}})
        if 'merged' in data:
            found.append({'id': 'merged-candidates', 'data': {'programmes': data['merged']}})
        if 'context_length' in data:
            found.append({'id': 'answer-input', 'data': {'context_characters': data['context_length']}})
        if 'answer' in data:
            found.append({'id': 'answer-output', 'data': {'characters': len(data['answer'] or '')}})
        if 'cited' in data:
            found.append({'id': 'citations', 'data': {
                'cited': data['cited'], 'invalid': data['invalid'], 'uncited': data['uncited']}})
    return found


def result(state, record):
    """The answer and the records it was written from, for the chat message."""
    cited = set((state.get('report') or {}).get('cited', []))
    programmes = []
    for entry in state.get('entries') or []:
        movie = entry['movie']
        if movie['uid'] not in cited:
            continue
        programmes.append({'uid': movie['uid'], 'title': movie['title'],
                           'source_psm': movie['uid'].split(':')[0], 'description': movie.get('description'),
                           'duration_s': movie.get('duration'), 'audio_languages': movie.get('audio_languages'),
                           'year': (movie.get('releaseDate') or '')[:4], 'programme_url': movie.get('programme_url'),
                           'cited': True})
    return {'question': record['query'], 'answer': state.get('answer'), 'route': state.get('route'),
            'programmes': programmes, 'timing': {'total_seconds': record['timing']['total_seconds']}}
