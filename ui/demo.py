"""Replay of recorded pipeline runs, so the chat can be shown without the cluster.

The answers, record ids and step names come from runs documented in
docs/evaluations/BILINGUAL_2026-11-10.md, with the route the current rules
give for the same question. The state has the same shape as the real
/api/jobs/<id> answer, so the page cannot tell the two apart.

    python -m ui.server --demo
"""
import re
import time
from uuid import uuid4

GOTTESGARTEN = 'ard:mediathek:Y3JpZDovL2JyLmRlL2Jyb2FkY2FzdC9lOTU5NGYyMy02MjUzLTQ1OTUtYTBiZS1lYTRkMmRmNDdiZmFfb25saW5lYnJvYWRjYXN0'
NO_ANGELS = 'ard:mediathek:Y3JpZDovL2JyLmRlL2Jyb2FkY2FzdC9GMjAyNVdPMDI0ODc1QTA'

SEARCH_STEPS = [('Route query', 1.12), ('Search database', 0.04), ('BM25 database search', 0.84),
                ('Decision model', 0.01), ('Fuse results', 0.02), ('Format LLM context', 0.01),
                ('LLM rewrite', 0.02), ('Write answer', 16.4), ('Check citations', 0.02),
                ('Verify answer', 0.02), ('Critique answer', 1.6), ('Fact-check', 0.5), ('Show summary', 0.01)]

RUNS = [
    {'match': ('gottesgarten',),
     'question': 'Find the programme Gottesgarten and tell me what it is about and how long it lasts.',
     'route': {'tool': 'search_db', 'query': 'Gottesgarten', 'filters': {}},
     'retrieval': {'retrieval_mode': 'qdrant-hybrid', 'collection': 'psm_programmes'},
     'counts': {'ard': 1},
     'programmes': [
         {'uid': GOTTESGARTEN, 'title': 'Gottesgarten', 'source_psm': 'ard', 'duration_s': 5246,
          'audio_languages': ['de'], 'description': 'In a Nuremberg hotel the travesti artist Elias Schaller is found stabbed. '
          'Detective Felix Voss and his new colleague Emilia Rathgeber follow the case to the countryside of Gottesgarten.',
          'availability_status': 'unknown', 'cited': True}],
     'answer': '**Gottesgarten** (2026) [%s] is a German TV film that follows a murder investigation and its aftermath.\n\n'
               'In a Nuremberg hotel the travesti artist Elias Schaller is found stabbed. Detective Felix Voss and his new '
               'colleague Emilia Rathgeber first suspect the red-light district, but the DNA evidence leads them to the '
               'countryside of Gottesgarten.\n\nIt lasts 5246 seconds, about 87 minutes. Availability is unknown and '
               'playback has not been tested.' % GOTTESGARTEN},
    {'match': ('german', 'tysk', 'ard'),
     'question': 'Find programmes from ARD with German audio that are no longer than 30 minutes.',
     'route': {'tool': 'search_db', 'query': '',
               'filters': {'source': 'ard', 'audio_language': 'de', 'max_duration_minutes': '30'}},
     'retrieval': {'retrieval_mode': 'bm25-filter-only', 'collection': 'psm_programmes'},
     'counts': {'ard': 1},
     'programmes': [
         {'uid': NO_ANGELS, 'title': 'No Angels: Wie der Kampf um "Daylight" sie zu Stars machte', 'source_psm': 'ard',
          'duration_s': 894, 'audio_languages': ['de'], 'availability_status': 'unknown', 'cited': True}],
     'answer': '**No Angels: Wie der Kampf um "Daylight" sie zu Stars machte** [%s] is an ARD programme with German audio '
               'and a running time of 894 seconds, about 15 minutes.\n\nIts availability is unknown as of 29 October 2026, '
               'and the official programme link is not provided.' % NO_ANGELS},
    {'match': ('hej', 'hi', 'hello', 'help', 'hvad kan'),
     'question': 'Hi, what can you help me with?',
     'route': {'tool': 'llm_answer'},
     'steps': [('Route query', 0.96), ('Direct answer', 3.4)],
     'answer': 'I can help you find programmes from 3Cat and ARD. Ask for a title, a subject, a language or a maximum '
               'length, and every programme I show comes with its broadcaster.'},
]


def pick(question):
    words = set(re.findall(r"\w+", question.casefold()))
    for run in RUNS:
        if any(set(phrase.split()) <= words for phrase in run['match']):
            return run
    return RUNS[0]


def event(run, label):
    """The trace event the worker records when the step with this label is done, or None."""
    route, programmes = run['route'], run.get('programmes', [])
    if label == 'Route query':
        return 'applied-route', {'tool': route['tool'], 'query': route.get('query'), 'filters': route.get('filters') or {}}
    if label == 'Search database':
        return 'database-request', {'query': route['query'], 'filters': route['filters'], 'limit_per_source': 5}
    if label == 'BM25 database search':
        return 'search-execution', {**run['retrieval'], 'results_per_source': run['counts']}
    if label == 'Fuse results':
        return 'merged-candidates', {'programmes': [{'uid': p['uid'], 'title': p['title']} for p in programmes]}
    if label == 'LLM rewrite':
        context = sum(len(p.get('description', '')) + 200 for p in programmes)
        return 'answer-input', {'question': run['question'], 'context_characters': context}
    if label in ('Write answer', 'Direct answer'):
        return 'answer-output', {'characters': len(run['answer'])}
    if label == 'Check citations':
        return 'citations', {'cited': [p['uid'] for p in programmes], 'invalid': [], 'uncited': []}
    return None


class DemoJobs:
    timeout = 240

    def __init__(self, speed=1.0):
        self.speed = speed
        self.states = {}

    def start(self, question):
        identifier = uuid4().hex
        self.states[identifier] = (pick(question), time.time())
        return identifier

    def get(self, identifier):
        if identifier not in self.states:
            return None
        run, started = self.states[identifier]
        elapsed = (time.time() - started) * self.speed
        # the steps that have started by now, and the trace events of those that are done
        steps, at = [], 0.0
        events = [{'id': 'original', 'label': 'Original question', 'data': {'question': run['question']}}]
        for number, (label, seconds) in enumerate(run.get('steps', SEARCH_STEPS), 1):
            if elapsed >= at + seconds:
                steps.append({'number': number, 'label': label, 'status': 'complete', 'seconds': seconds})
                found = event(run, label)
                if found:
                    events.append({'id': found[0], 'label': label, 'data': found[1]})
            elif elapsed >= at:
                steps.append({'number': number, 'label': label, 'status': 'running', 'seconds': None})
            at += seconds
        state = {'status': 'running', 'elapsed': round(elapsed, 2), 'steps': steps,
                 'phase': steps[-1]['label'] if steps else 'Preparing request',
                 'request_trace': {'schema_version': 1, 'events': events}}
        if elapsed >= at:
            state['status'] = 'complete'
            state['result'] = {'question': run['question'], 'answer': run['answer'], 'route': run['route'],
                               'programmes': run.get('programmes', []), 'request_trace': state['request_trace'],
                               'timing': {'total_seconds': round(at, 3)}}
        return state
