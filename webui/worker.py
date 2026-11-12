"""One isolated question; uses the same pipeline as the terminal chat."""
import json
import os
from pathlib import Path
import sys
import time


def write(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, default=str))
    temporary.replace(path)


BACKENDS = ('bm25', 'qdrant-hybrid')


def load_backend(root, backend, metadata):
    """Both choices use the very same verified source and lexical indexes."""
    if backend not in BACKENDS:
        raise ValueError('Unknown retrieval backend')
    from retrieval.hybrid_source import validate
    from retrieval.bm25 import BM25Search
    release, rows, indexes = validate(root/'source', metadata['release'])
    if release['counts'] != metadata['counts']:
        raise ValueError('Deployment/source counts mismatch')
    if backend == 'qdrant-hybrid':
        from retrieval.qdrant_search import QdrantHybridSearch
        from retrieval.qdrant_store import QdrantStore
        # Existing read-only host credential; never sent to browser or logs.
        store = QdrantStore(key_file='/home/daki/p5-qdrant/deploy/qdrant/.runtime/read-api-key')
        search = QdrantHybridSearch(root/'manifest.json', store=store)
        if search.release != release:
            raise ValueError('Backend source mismatch')
    else:
        class PinnedBM25:
            search = BM25Search.search
            def __init__(self):
                self.indexes, self.programmes = indexes, rows
                self.dense, self.release = False, release
        search = PinnedBM25()
    return search, rows


def run(deployment, job):
    worker_started = time.monotonic()
    root, job = Path(deployment).resolve(), Path(job).resolve()
    from webui.progress import Progress, timing_text
    progress = Progress(lambda data: write(job/'progress.json', data))
    metadata = json.loads((root/'deployment.json').read_text())
    request = json.loads((job/'request.json').read_text())
    backend = request.get('backend', 'bm25')
    if backend not in BACKENDS:
        raise ValueError('Unknown retrieval backend')
    os.environ.update(CATALOG_FORMAT='psm-jsonl', DATA_BACKEND='local', MINIO_RELEASE='',
                      RETRIEVAL_DENSE='false', DECISION_MODEL='functiongemma',
                      OLLAMA_HOST='http://172.24.198.45:11434', OLLAMA_MODEL='gpt-oss:20b')
    from eval.tracing import Trace
    import orchestrator
    from retrieval.catalogue_search import CatalogueSearch
    from models.decision import DecisionModel
    from webui.request_trace import ObservedBackend, observed_answer_call, public_trace

    active_trace = None
    class ObservedTrace(Trace):
        def __init__(self, question):
            nonlocal active_trace
            super().__init__(question)
            active_trace = self
            progress.update(self.record)

        def step(self, title):
            super().step(title)
            progress.update(self.record)

        def add(self, **data):
            super().add(**data)
            progress.update(self.record)

        def mark(self, name):
            value = super().mark(name)
            progress.update(self.record)
            return value

        def finish(self):
            super().finish()
            progress.update(self.record)

    orchestrator.Trace = ObservedTrace
    orchestrator.PRINT_SEARCH = False
    measured = time.monotonic()
    search, rows = load_backend(root, backend, metadata)
    catalogue_seconds = time.monotonic()-measured
    measured = time.monotonic()
    decision_model = DecisionModel()
    router_setup_seconds = time.monotonic()-measured
    question = request['question']
    def emit(**values):
        active_trace.add(**values)

    import retrieval.bm25 as answer_pipeline
    import models.generation as direct_pipeline
    def writing_answer():
        return active_trace.record['steps'][-1]['title'] in ('Write answer', 'Direct answer')
    answer_pipeline.ask_llm = observed_answer_call(answer_pipeline.ask_llm, emit, writing_answer)
    direct_pipeline.ask_llm = observed_answer_call(direct_pipeline.ask_llm, emit, writing_answer)
    trace = orchestrator.answer_query(question, CatalogueSearch(vod=ObservedBackend(search, emit),
                                      enable_live=False, vod_backend=backend), decision_model)
    data = {}
    for step in trace.record['steps']:
        data.update(step['data'])
    lookup = {r['uid']: r for source_rows in rows.values() for r in source_rows}
    allowed = ('uid', 'title', 'description', 'source_psm', 'duration_s', 'audio_languages',
               'subtitle_languages', 'categories', 'age_min', 'programme_url',
               'availability_status', 'availability_evaluated_at', 'playback_tested')
    from data.presentation import title_parts
    programmes = []
    for entry in data.get('merged', []):
        row = lookup.get(entry['uid'])
        if row:
            programmes.append({**{k: row.get(k) for k in allowed}, **title_parts(row), 'rrf': entry.get('rrf'),
                               'cited': row['uid'] in data.get('cited', [])})
    route = trace.record['steps'][0]['data'].get('route')
    retrieval = getattr(search, 'last_query', None) or {'retrieval_mode': 'not-used' if isinstance(route, dict) and route.get('tool') == 'llm_answer' else 'bm25', 'source_release': metadata['release']}
    from models.answer_language import resolve_input_language
    result = {'extra_timing':{'catalogue_preparation':round(catalogue_seconds,6),
              'router_setup':round(router_setup_seconds,6), 'worker_elapsed':round(time.monotonic()-worker_started,6)},
              'language':resolve_input_language(question), 'backend': backend, 'retrieval': retrieval, 'question': question, 'answer': data.get('answer', ''), 'route': route,
              'programmes': programmes, 'citation_reference_map': data.get('citation_reference_map', {}),
              'model_citations': data.get('model_citations', []), 'timing': trace.record['timing'], 'timing_text': timing_text(trace),
              'request_trace': public_trace(trace.record),
              'checks': {k: data.get(k) for k in ('invalid', 'uncited', 'cited', 'verdict')},
              'message': data.get('error') or data.get('result'),
              'metadata': {k: metadata[k] for k in ('commit', 'release', 'counts')}}
    write(job/'result.json', result)


if __name__ == '__main__':
    run(*sys.argv[1:])
