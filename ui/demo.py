"""Replays recorded runs, so the chat can be shown without the cluster.

Each file in ui/demo/ is the last answer of /api/jobs/<id> from the real
pipeline, with the question added. The replay shows the steps one by one with
their recorded times.

    python -m ui.server --demo
"""
import json
from pathlib import Path
import re
import time
from uuid import uuid4

from eval.executions import snapshot, stage_badges

RUNS = [json.loads(path.read_text()) for path in sorted((Path(__file__).parent / 'demo').glob('*.json'))]


def words(text):
    return set(re.findall(r'\w+', text.casefold()))


QUESTIONS = [run['question'] for run in RUNS]
# the welcome examples: the greeting is replaced by "How does the system work?", which the page answers itself
EXAMPLES = [run['question'] for run in RUNS if run['steps'][-1]['label'] != 'Direct answer']


def pick(question):
    """The recorded run whose question shares the most words with this one."""
    return max(RUNS, key=lambda run: len(words(run['question']) & words(question)))


def with_explanation(run):
    """Older recordings have no explanation; build the part the recorded route gives."""
    result = dict(run['result'])
    result['availability_unfiltered_demo'] = True
    if 'explanation' not in result:
        from ui.pipeline import explanation

        route = next((step['data'].get('route') for step in run['steps'] if step['data'].get('route')), None)
        result['explanation'] = explanation(route, len(result.get('programmes') or []))
    from eval.filter_audit import evaluate_filters
    route = next((step['data'].get('route') for step in reversed(run['steps'])
                  if isinstance(step['data'].get('route'), dict)), {})
    if route.get('tool') == 'search_db':
        from retrieval.explain import SEARCH_FIELDS
        result['metrics'] = dict(result.get('metrics') or {})
        filters = {key: value for key, value in (route.get('filters') or {}).items() if key not in SEARCH_FIELDS}
        audit = evaluate_filters(result.get('programmes') or [], filters,
                                 run.get('evaluation_expected_filters'), scope='cited_programmes_replay')
        for section in ('applied', 'expected'):
            audit[section].pop('rows', None)
        result['metrics']['filter_audit'] = audit
    from ui.pipeline import search_details
    result['details'] = search_details(result)
    return result


class DemoJobs:
    def __init__(self, speed=1.0):
        self.speed = speed
        self.jobs = {}

    def start(self, question):
        identifier = uuid4().hex
        self.jobs[identifier] = (pick(question), time.monotonic(), question)
        return identifier

    def get(self, identifier):
        if identifier not in self.jobs:
            return None
        run, started, _question = self.jobs[identifier]
        elapsed = (time.monotonic() - started) * self.speed
        steps, at, active_seconds = [], 0.0, 0.0
        for step in run['steps']:
            if elapsed < at:
                break
            # a step that is still running has no time and no data yet
            if elapsed >= at + step['seconds']:
                steps.append(step)
            else:
                active_seconds = elapsed - at
                steps.append(dict(step, seconds=None, data={}))
            at += step['seconds']
        from ui.pipeline import thoughts

        if elapsed < at:
            return {'status': 'running', 'elapsed': round(elapsed, 2), 'thoughts': thoughts({'steps': steps}),
                    'stages': stage_badges(steps, 'running', active_seconds), 'steps': steps}
        state = {'status': 'complete', 'elapsed': round(at, 2), 'steps': steps, 'thoughts': thoughts({'steps': steps}),
                 'stages': stage_badges(steps, 'complete'), 'result': with_explanation(run)}
        if run['question'].casefold() != _question.casefold():
            # say which recorded question is shown, so the answer is not mistaken for this one
            state['replay_of'] = run['question']
        return state

    def execution(self, identifier):
        state = self.get(identifier)
        if state:
            return snapshot(self.jobs[identifier][2], state['steps'], state['status'], state['elapsed'])
