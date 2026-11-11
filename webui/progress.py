"""User-facing pipeline progress, independent of model-generated text."""
import time

LABELS = ('Klargør data og indeks', 'Forstår spørgsmålet', 'Søger i kataloget',
          'Genererer svaret', 'Kontrollerer svaret', 'Klargør resultatet')
PHASES = {'Route query': 1, 'Search database': 2, 'BM25 database search': 2,
          'Decision model': 2, 'Fuse results': 2, 'Merge sources': 2, 'Format LLM context': 2,
          'LLM rewrite': 3, 'Write answer': 3, 'Direct answer': 3,
          'Verify answer': 4, 'Check citations': 4, 'Critique answer': 4, 'Fact-check': 4,
          'Show summary': 5}


class Progress:
    def __init__(self, save, clock=time.time):
        self.save, self.clock = save, clock
        self.current, self.started = 0, clock()
        self.steps = [{'label': label, 'status': 'waiting', 'seconds': None} for label in LABELS]
        self.steps[0]['status'] = 'running'
        self.phase('Klargør data og indeks')

    def phase(self, title):
        now = self.clock()
        index = PHASES.get(title, self.current)
        if index > self.current:
            self.steps[self.current].update(status='complete', seconds=round(now-self.started, 2))
            for skipped in range(self.current+1, index):
                self.steps[skipped]['status'] = 'skipped'
            self.current, self.started = index, now
            self.steps[index]['status'] = 'running'
        self.save({'phase': title, 'step': self.current+1, 'phase_started': self.started,
                   'steps': self.steps})

    def finish(self):
        now = self.clock()
        self.steps[self.current].update(status='complete', seconds=round(now-self.started, 2))
        for index in range(self.current+1, len(self.steps)):
            self.steps[index]['status'] = 'skipped'
        self.save({'phase': 'Færdig', 'step': len(self.steps), 'phase_started': now, 'steps': self.steps})
