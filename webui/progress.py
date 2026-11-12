"""Expose actual Trace steps and the terminal's own timing formatter."""
from contextlib import redirect_stdout
import io
import time
from webui.request_trace import public_trace

LABELS = ('Route query', 'Search database', 'BM25 database search', 'Decision model',
          'Fuse results', 'Merge sources', 'Format LLM context', 'LLM rewrite',
          'Write answer', 'Verify answer', 'Check citations', 'Critique answer',
          'Fact-check', 'Show summary')


def timing_text(trace):
    output = io.StringIO()
    with redirect_stdout(output):
        trace.print_timing_summary()
    return output.getvalue().strip('\n')


class Progress:
    def __init__(self, save, clock=time.time):
        self.save, self.clock = save, clock
        self.query_started = None
        self.save({'phase': 'Preparing data and indexes', 'step': 0, 'phase_started': clock(), 'steps': []})

    def update(self, record):
        """Numbers/names come from Trace, never from an independently grouped list."""
        steps = record['steps']
        if not steps:
            self.save({'phase': 'Preparing request', 'step': 0, 'phase_started': self.clock(),
                       'steps': [], 'request_trace': public_trace(record)})
            return
        if self.query_started is None:
            self.query_started = self.clock()-steps[0]['start']
        timing = record.get('timing')
        rows = []
        search_text = None
        for i, step in enumerate(steps):
            if 'keywords' in step['data']:
                search_text = step['data']['keywords']
            duration = (timing['steps'][i]['seconds'] if timing else
                        round(steps[i+1]['start']-step['start'], 4) if i+1 < len(steps) else None)
            rows.append({'number': step['step'], 'label': step['title'],
                         'status': 'complete' if duration is not None else 'running', 'seconds': duration})
        self.save({'phase': steps[-1]['title'], 'step': steps[-1]['step'],
                   'phase_started': self.query_started+steps[-1]['start'], 'steps': rows,
                   'search_text': search_text, 'marks': record.get('marks', {}),
                   'request_trace': public_trace(record)})
