"""One isolated question; uses the same pipeline as the terminal chat."""
import hashlib
import json
import os
from pathlib import Path
import sys


def write(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, default=str))
    temporary.replace(path)


def run(deployment, job):
    root, job = Path(deployment).resolve(), Path(job).resolve()
    metadata = json.loads((root/'deployment.json').read_text())
    for name, info in metadata['files'].items():
        path = root/'catalogue'/name
        if path.stat().st_size != info['size'] or hashlib.sha256(path.read_bytes()).hexdigest() != info['sha256']:
            raise ValueError('Catalogue checksum mismatch')
    os.environ.update(CATALOG_FORMAT='psm-jsonl', DATA_BACKEND='local', MINIO_RELEASE='',
                      CATALOG_DIR=str(root/'catalogue'), INDEX_DIR=str(root/'indexes'),
                      RETRIEVAL_DENSE='false', DECISION_MODEL='functiongemma',
                      OLLAMA_HOST='http://172.24.198.45:11434', OLLAMA_MODEL='gpt-oss:20b')
    from eval.tracing import Trace
    import orchestrator
    from retrieval.bm25 import BM25Search
    from retrieval.catalogue_search import CatalogueSearch
    from models.decision import DecisionModel

    class ObservedTrace(Trace):
        def step(self, title):
            super().step(title)
            write(job/'progress.json', {'phase': title})

    orchestrator.Trace = ObservedTrace
    orchestrator.PRINT_SEARCH = False
    search = BM25Search(dense=False)
    if {p: len(i.movies) for p, i in search.indexes.items()} != metadata['counts']:
        raise ValueError('Catalogue counts mismatch')
    question = json.loads((job/'request.json').read_text())['question']
    trace = orchestrator.answer_query(question, CatalogueSearch(vod=search, enable_live=False), DecisionModel())
    data = {}
    for step in trace.record['steps']:
        data.update(step['data'])
    lookup = {r['uid']: r for rows in search.programmes.values() for r in rows}
    allowed = ('uid', 'title', 'description', 'source_psm', 'duration_s', 'audio_languages',
               'subtitle_languages', 'categories', 'age_min', 'programme_url',
               'availability_status', 'availability_evaluated_at', 'playback_tested')
    programmes = []
    for entry in data.get('merged', []):
        row = lookup.get(entry['uid'])
        if row:
            programmes.append({**{k: row.get(k) for k in allowed}, 'rrf': entry.get('rrf'),
                               'cited': row['uid'] in data.get('cited', [])})
    route = trace.record['steps'][0]['data'].get('route')
    result = {'question': question, 'answer': data.get('answer', ''), 'route': route,
              'programmes': programmes, 'timing': trace.record['timing'],
              'checks': {k: data.get(k) for k in ('invalid', 'uncited', 'cited', 'verdict')},
              'message': data.get('error') or data.get('result'),
              'metadata': {k: metadata[k] for k in ('commit', 'release', 'counts')}}
    write(job/'result.json', result)


if __name__ == '__main__':
    run(*sys.argv[1:])
