"""One model call per question: compare raw output and the actual production rules."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import time
from uuid import uuid4

from config import ROOT
from eval.router_audit import assess, rows_from_cases, summarize
from eval.tracing import Trace
from finetune.common import parse_call


def digest(data):
    return hashlib.sha256(data).hexdigest()


def route_call(route):
    if route is None:
        return None
    args = dict(route.get('filters') or {}) if route['tool'] == 'search_db' else {}
    if route.get('query'):
        args['query'] = route['query']
    return {'name': route['tool'], 'arguments': args}


def run_question(router, row, repeat):
    trace = Trace(row['question'])
    route, error = None, None
    started = time.perf_counter()
    try:
        with trace.capture():
            route = router.route(row['question'], trace=trace)
    except Exception as failure:
        error = {'type': type(failure).__name__, 'message': str(failure)}
    seconds = time.perf_counter() - started
    data = {key: value for step in trace.record['steps'] for key, value in step['data'].items()}
    raw = parse_call(data.get('router_raw', ''))
    final = route_call(route)
    calls = [event for event in trace.record['operations'] if event['kind'] == 'call']
    return {**{key: row[key] for key in ('id', 'pair_id', 'question', 'language', 'kind', 'reason', 'regression')},
            'repeat': repeat, 'expected': row['call'], 'raw_text': data.get('router_raw'),
            'parsed_route': data.get('router_parsed'), 'final_route': route,
            'corrections': data.get('subtitle_corrections', []) + data.get('duration_corrections', []),
            'raw': raw, 'final': final, 'error': error, 'seconds': round(seconds, 6),
            'model_seconds': round(sum(event['seconds'] for event in calls), 6) if calls else None,
            'operations': calls, 'assessment': {stage: assess(row['call'], call)
                                               for stage, call in (('raw', raw), ('final', final))},
            'text_review': {**row['text_review'], 'required': row['text_review']['required'] or any(
                key in {'query', 'genres', 'keywords', 'description'}
                for call in (raw, final) if call for key in call['arguments']),
                'status': 'pending' if row['text_review']['required'] or any(
                    key in {'query', 'genres', 'keywords', 'description'}
                    for call in (raw, final) if call for key in call['arguments']) else 'not_required', 'note': 'Requirement correctness does not verify free-text meaning.'}}


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()


def installed(client, name):
    result = client.list().model_dump(mode='json')
    return next((model for model in result['models'] if model['model'] == name), None)


def run_audit(cases, model, output=None, repeats=1, limit=None, warmup=1):
    from models import decision
    from models.llm import HOST
    from ollama import Client

    if repeats < 1 or warmup < 0 or (limit is not None and limit < 1):
        raise ValueError('repeats/limit must be positive; warmup must be non-negative')
    cases = Path(cases)
    payload = cases.read_bytes()
    dataset = json.loads(payload)
    rows = rows_from_cases(dataset)
    if limit is not None:
        rows = rows[:limit * 2]  # paired questions always stay together
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid4().hex[:8]
    output = Path(output) if output else ROOT / 'finetune/output' / f'eval_audit_{run_id}.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.with_suffix('.jsonl').exists():
        raise ValueError('Use a new output path; existing runs are never overwritten')

    # Only this benchmark process uses the bounded client. Never pull or replace a model.
    decision.client = Client(host=HOST, timeout=60)
    before = installed(decision.client, model)
    if before is None:
        raise RuntimeError(f"Model {model!r} is not installed; no download or fallback attempted")
    router = decision.DecisionModel(model=model, fallback=False)
    files = ['models/decision.py', 'models/router_rules.py', 'models/tool.py',
             'models/movie_query_template.xml', 'config/psm.yaml', 'config/decision.yaml',
             'config/fusion.yaml', 'eval/router_audit.py', 'finetune/router_audit.py', 'finetune/common.py']
    manifest = {'run_id': run_id, 'created_at': datetime.now(timezone.utc).isoformat(),
                'git_commit': git('rev-parse', 'HEAD'), 'git_status': git('status', '--porcelain'),
                'dataset': dataset['id'], 'dataset_sha256': digest(payload),
                'gold_provenance': dataset.get('provenance'), 'model': before,
                'prompt': router.system_prompt, 'num_predict': router.num_predict,
                'temperature': 0, 'think': router.think, 'timeout_seconds': 60,
                'python': platform.python_version(), 'platform': platform.platform(),
                'file_sha256': {name: digest((ROOT / name).read_bytes()) for name in files},
                'tool_schema': decision.TOOLS, 'epg_timezone': decision.load_yaml('psm.yaml')['epg_timezone'],
                'requested_repeats': repeats, 'planned_questions': len(rows) * repeats}
    # An exact local overlap check does not prove conceptual independence from training.
    from finetune.build_dataset import question_key
    overlap = {}
    for name in ('finetune/seed.jsonl', 'finetune/data/train.jsonl', 'finetune/data/val.jsonl'):
        file = ROOT / name
        if file.is_file():
            questions = {question_key(json.loads(line)['question']) for line in file.read_text().splitlines() if line.strip()}
            overlap[name] = {'sha256': digest(file.read_bytes()),
                             'matching_ids': [row['id'] for row in rows if question_key(row['question']) in questions]}
        else:
            overlap[name] = {'status': 'not_available_in_checkout'}
    manifest['training_overlap'] = overlap
    warmups = [run_question(router, rows[0], 0) for _ in range(warmup)]
    records = []
    started = time.perf_counter()
    with output.with_suffix('.jsonl').open('x', encoding='utf-8') as journal:
        journal.write(json.dumps({'manifest': manifest}, ensure_ascii=False) + '\n')
        journal.flush()
        for repeat in range(1, repeats + 1):
            ordered = rows if repeat % 2 else [row for i in range(0, len(rows), 2) for row in reversed(rows[i:i+2])]
            for row in ordered:
                record = run_question(router, row, repeat)
                records.append(record)
                journal.write(json.dumps(record, ensure_ascii=False) + '\n')
                journal.flush()
                print(f"{len(records)}/{len(rows) * repeats} {row['id']} raw={record['assessment']['raw']['scores']['requirements_exact']} final={record['assessment']['final']['scores']['requirements_exact']}", flush=True)
    audit = summarize(records)
    after = installed(decision.client, model)
    manifest['model_digest_unchanged'] = after is not None and before['digest'] == after['digest']
    result = {'schema_version': 1, 'run_id': run_id, 'model': model + ' (paired audit)',
              'split': dataset['id'], 'scores': audit['stages']['final']['scores'],
              'confusion': audit['stages']['final']['confusion'], 'audit': audit,
              'seconds': round(time.perf_counter() - started, 3), 'manifest': manifest,
              'warmup': warmups, 'records': records}
    temporary = output.with_suffix('.tmp')
    temporary.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    temporary.replace(output)
    print(f"Report: {output}")
    print(json.dumps({stage: values['scores']['all'] for stage, values in audit['stages'].items()}, indent=2))
    return result


def main():
    """Attach explicit meaning judgments to a saved run; no model calls."""
    import argparse
    from eval.router_audit import apply_reviews

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument('--input', required=True, help='saved audit JSON')
    parser.add_argument('--reviews', required=True, help='run-bound meaning judgments JSON')
    parser.add_argument('--output', required=True, help='new report path, normally eval_*.json')
    args = parser.parse_args()
    source, review_file, output = Path(args.input), Path(args.reviews), Path(args.output)
    if output.exists():
        parser.error('Output already exists; use a new path')
    content = source.read_bytes()
    report, reviews = json.loads(content), json.loads(review_file.read_bytes())
    if reviews.get('source_sha256') != digest(content):
        parser.error('Reviews must name the exact source report SHA256')
    apply_reviews(report, reviews)
    report['manifest']['meaning_review'] = {'source_sha256': digest(content),
        'review_sha256': digest(review_file.read_bytes()), 'reviewer': reviews['reviewer'],
        'scorer_sha256': digest((ROOT / 'eval/router_audit.py').read_bytes())}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Reviewed report: {output}')


if __name__ == '__main__':
    main()
