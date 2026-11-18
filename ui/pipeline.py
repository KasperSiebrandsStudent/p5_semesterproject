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

# what the flowchart shows from each step of the trace (ui/static/app.js)
SHOWN = ('route', 'results_per_source', 'merged', 'context_length', 'answer', 'cited', 'invalid')


class Jobs:
    def __init__(self):
        start_llm()
        self.graph = build_graph(BM25Search(), load_decision_model())
        # Live TV: keep the programme guides fresh in the background
        from data.psm.live import GUIDE
        GUIDE.start()
        self.jobs = {}
        self.busy = threading.Lock()

    def start(self, question):
        """Start a question in the background, or return None if one is running."""
        if not self.busy.acquire(blocking=False):
            return None
        identifier = uuid4().hex
        self.jobs[identifier] = {'trace': Trace(question), 'state': None, 'error': None, 'started': time.time()}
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
        job = self.jobs.get(identifier)
        if job is None:
            return None
        record = job['trace'].record
        state = {'status': 'running', 'elapsed': round(time.time() - job['started'], 2), 'steps': steps(record)}
        if job['error']:
            state.update(status='error', error=job['error'])
        elif record['timing']:
            state.update(status='complete', result=result(job['state'], record))
        elif record.get('streamed_answer'):
            state['result'] = {'answer': record['streamed_answer'], 'programmes': []}
        return state


def steps(record):
    """The trace steps with their time and data. The last one runs until the trace is done."""
    rows = []
    for i, step in enumerate(record['steps']):
        if i + 1 < len(record['steps']):
            seconds = record['steps'][i + 1]['start'] - step['start']
        elif record['timing']:
            seconds = record['timing']['total_seconds'] - step['start']
        else:
            seconds = None
        rows.append({'label': step['title'], 'seconds': None if seconds is None else round(seconds, 2),
                     'data': {key: step['data'][key] for key in SHOWN if key in step['data']}})
    return rows


def result(state, record):
    """The answer and the programmes it cites, for the chat message."""
    cited = (state.get('report') or {}).get('cited', [])
    programmes = []
    for entry in state.get('entries') or []:
        movie = entry['movie']
        if movie['uid'] in cited:
            programmes.append({'uid': movie['uid'], 'title': movie['title'], 'source': movie['uid'].split(':')[0],
                               'description': movie.get('description'), 'duration': movie.get('duration'),
                               'audio_languages': movie.get('audio_languages'),
                               'year': (movie.get('releaseDate') or '')[:4], 'url': movie.get('programme_url'),
                               'age_rating': movie.get('age_rating'),
                               'subtitle_languages': movie.get('subtitle_languages'),
                               'available_until': movie.get('available_until'),
                               'start_time': movie.get('start_time'), 'end_time': movie.get('end_time'),
                               'running_state': movie.get('running_state'),
                               'metadata_missing': movie.get('metadata_missing', [])})
    return {'answer': state.get('answer'), 'programmes': programmes,
            'total_seconds': record['timing']['total_seconds']}
