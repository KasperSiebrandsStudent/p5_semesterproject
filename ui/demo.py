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

RUNS = [json.loads(path.read_text()) for path in sorted((Path(__file__).parent / 'demo').glob('*.json'))]


def words(text):
    return set(re.findall(r'\w+', text.casefold()))


def pick(question):
    """The recorded run whose question shares the most words with this one."""
    return max(RUNS, key=lambda run: len(words(run['question']) & words(question)))


class DemoJobs:
    def __init__(self, speed=1.0):
        self.speed = speed
        self.jobs = {}

    def start(self, question):
        identifier = uuid4().hex
        self.jobs[identifier] = (pick(question), time.time())
        return identifier

    def get(self, identifier):
        if identifier not in self.jobs:
            return None
        run, started = self.jobs[identifier]
        elapsed = (time.time() - started) * self.speed
        steps, at = [], 0.0
        for step in run['steps']:
            if elapsed < at:
                break
            # a step that is still running has no time and no data yet
            steps.append(step if elapsed >= at + step['seconds'] else dict(step, seconds=None, data={}))
            at += step['seconds']
        if elapsed < at:
            return {'status': 'running', 'elapsed': round(elapsed, 2), 'steps': steps}
        return {'status': 'complete', 'elapsed': round(at, 2), 'steps': steps, 'result': run['result']}
