"""Catalogue-grounded bilingual routing audit; optional read-only BM25 replay.

This measures structured constraints independently of finding a known target.
It neither builds a database nor changes router/retriever behaviour.
"""
import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import pickle
import subprocess
import time


from eval.catalogue_metrics.checks import (check_route, evidence_digest, resolve_target, summarize, validate_dataset)

def run_routes(cases, host, model):
    import ollama
    import models.decision as decision
    from eval.tracing import Trace
    decision.client = ollama.Client(host=host, timeout=60)
    installed = {m.model: m.digest for m in decision.client.list().models}
    if model not in installed:
        raise RuntimeError(f'{model} is not installed; audit never pulls models')
    router = decision.DecisionModel(model=model, fallback=False)
    rows = []
    for n, case in enumerate(cases, 1):
        trace = Trace(case['query'])
        row = {'id': case['id'], 'pair_id': case['pair_id'], 'language': case['language'],
               'category': case['category'], 'target_id': case['target_id'], 'query': case['query']}
        started = time.perf_counter()
        try:
            with redirect_stdout(io.StringIO()), trace.capture():
                route = router.route(case['query'], trace=trace)
            raw = trace.record['steps'][0]['data']['router_raw']
            parsed = router._parse(raw, finetuned=router.finetuned)
            row.update(raw=raw, parsed=parsed, route=route,
                       raw_check=check_route(case, parsed or {}), check=check_route(case, route))
        except Exception as error:
            row.update(error=f'{type(error).__name__}: {error}', check={'structured_pass': False})
        row['route_seconds'] = round(time.perf_counter() - started, 4)
        rows.append(row)
        print(f"{n}/{len(cases)} {case['id']} structured={row['check']['structured_pass']}", flush=True)
    return rows, {'host': host, 'model': model, 'model_digest': installed[model], 'temperature': 0,
                  'num_predict': router.num_predict, 'inferences_per_question': 1}


def replay_bm25(rows, cases, targets, fields, index_dir):
    from models.decision import DecisionModel
    from models.query_builder import load_template
    from retrieval.bm25 import BM25Search, fuse
    from eval.tracing import Trace
    search = BM25Search.__new__(BM25Search)
    search.indexes = {}
    search.dense, search.dense_model, search.dense_indexes = False, None, {}
    hashes = {}
    for source in ['ARD', '3CAT']:
        path = Path(index_dir) / (source + '.pkl')
        # Only explicitly supplied, trusted existing application pickles.
        hashes[source] = hashlib.sha256(path.read_bytes()).hexdigest()
        with path.open('rb') as stream:
            search.indexes[source] = pickle.load(stream)
    movies = [m for index in search.indexes.values() for m in index.movies]
    resolved = {t['target_id']: resolve_target(t, movies, fields) for t in targets}
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    by_id = {c['id']: c for c in cases}
    for row in rows:
        target = resolved[by_id[row['id']]['target_id']]
        row['catalogue_validation'] = target
        route = row.get('route') or {}
        if target['status'] != 'verified':
            row['retrieval'] = {'status': 'not_scored_catalogue_drift'}
            continue
        if route.get('tool') != 'search_db':
            row['retrieval'] = {'status': 'not_searched', 'known_target_rank': None, 'hit_at_5': False}
            continue
        if route.get('include_live') or (route.get('filters') or {}).get('live'):
            row['retrieval'] = {'status': 'unsupported_live_route', 'known_target_rank': None, 'hit_at_5': False}
            continue
        started = time.perf_counter()
        try:
            with redirect_stdout(io.StringIO()):
                filled = router.build_filled(route.get('query', ''), route.get('filters'))
                rankings = search.search_rankings(filled, limit_per_source=10, mode=route.get('mode'))
                entries = fuse({k: v['bm25'] for k, v in rankings.items()}, Trace(row['query']),
                               query=' '.join(str(value) for spec, value in filled if spec.get('mode') == 'search'))
            uids = [e['movie']['uid'] for e in entries]
            rank = next((n for n, uid in enumerate(uids, 1) if uid in target['matching_uids']), None)
            row['retrieval'] = {'status': 'searched', 'known_target_rank': rank,
                                'hit_at_5': rank is not None, 'returned_uids': uids,
                                'seconds': round(time.perf_counter() - started, 4)}
        except Exception as error:
            row['retrieval'] = {'status': 'error', 'error': f'{type(error).__name__}: {error}'}
    return {'method': 'bm25', 'counts': {k: len(v.movies) for k, v in search.indexes.items()},
            'index_sha256': hashes, 'validation': resolved}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', default='eval/cases/catalogue_bilingual_100_v1.json')
    parser.add_argument('--output', default='eval/results/catalogue-100.json')
    parser.add_argument('--validate-only', action='store_true')
    parser.add_argument('--host', default='http://172.24.198.45:11434')
    parser.add_argument('--model', default='functiongemma-p5:latest')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--replay', help='Existing audit JSON; do not call the model again')
    parser.add_argument('--index-dir', help='Optional BM25 replay against existing trusted index files; never builds')
    args = parser.parse_args()
    raw = Path(args.input).read_bytes()
    data = json.loads(raw)
    validation = validate_dataset(data)
    if args.validate_only:
        print(json.dumps(validation))
        return
    if args.limit is not None and args.limit <= 0:
        parser.error('--limit must be positive')
    started_at = datetime.now(timezone.utc).isoformat()
    if args.replay:
        result = json.loads(Path(args.replay).read_text())
        if result['dataset_sha256'] != hashlib.sha256(raw).hexdigest():
            raise ValueError('Replay dataset differs from the original run')
    else:
        cases = data['cases'][:args.limit] if args.limit else data['cases']
        rows, model = run_routes(cases, args.host, args.model)
        revision = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
        result = {'started_at': started_at, 'dataset': args.input,
                  'dataset_sha256': hashlib.sha256(raw).hexdigest(), 'code_commit': revision,
                  'dataset_validation': validation, 'model': model, 'rows': rows}
    if args.index_dir:
        result['catalogue'] = replay_bm25(result['rows'], data['cases'], data['targets'], data['evidence_fields'], args.index_dir)
    result['summary'] = summarize(result['rows'])
    result['finished_at'] = datetime.now(timezone.utc).isoformat()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result['summary']['by_language'], ensure_ascii=False))


if __name__ == '__main__':
    main()
