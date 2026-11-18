"""Repeat bilingual router/filter checks without training or changing the database.

    python -m eval.router_filters --replay capture.json --snapshot records.json --output results
    python -m eval.router_filters --model functiongemma-p5:latest --snapshot records.json --output results

The model must already be installed. Missing models are not pulled or replaced.
Filter execution examines the whole snapshot, without search text or ranking.
"""
import argparse
import hashlib
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from config import ROOT, load_yaml
from eval.filters import compare_filters, filter_metrics, filter_status
from eval.tracing import Trace
from models.query_builder import load_template, matches

DEFAULT_CASES = ROOT / 'eval/cases/router_filters_v1.json'


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def assess(case, route, records, builder):
    wanted = case['expected_filters']
    unsupported = sorted(set(wanted) - set(builder.template))
    route_filters = route.get('filters') or {}
    filled = builder.build_filled(route.get('query'), route_filters) if route.get('tool') == 'search_db' else []
    typed = [(spec, value) for spec, value in filled if spec.get('mode') != 'search']
    applied = {spec.tag: value for spec, value in typed}
    expected_ids = [row['id'] for row in records if filter_status(row, wanted)['status'] == 'match']
    # Excludes ranking/search text deliberately: this isolates the filters.
    returned = [row for row in records if all(matches(row, spec, value) for spec, value in typed)] if route.get('tool') == 'search_db' else []
    known_filled = builder.build_filled('', wanted)
    known_returned = [row for row in records if all(matches(row, spec, value) for spec, value in known_filled)]
    filter_check = compare_filters(wanted, route_filters)
    applied_check = compare_filters(wanted, applied)
    tool_ok = route.get('tool') == case['expected_tool']
    return {
        'schema_status': 'unsupported' if unsupported else 'supported',
        'unsupported_fields': unsupported,
        'tool_ok': tool_ok,
        'route_filters_ok': tool_ok and not any(filter_check.values()),
        'applied_filters_ok': tool_ok and not any(applied_check.values()),
        'route_filter_check': filter_check,
        'applied_filter_check': applied_check,
        'applied_filters': applied,
        'expected_known_match_count': len(expected_ids),
        'route_filter_execution': filter_metrics(returned, wanted, expected_ids),
        'known_arguments_execution': filter_metrics(known_returned, wanted, expected_ids),
        'execution_scope': 'Whole snapshot with typed filters only; no query-text search, top-k or answer generation.',
    }


def summarize(rows):
    completed = [row for row in rows if 'assessment' in row]
    supported = [row for row in rows if row.get('schema_status', row.get('assessment', {}).get('schema_status')) == 'supported']
    unsupported = [row for row in rows if row.get('schema_status', row.get('assessment', {}).get('schema_status')) == 'unsupported']
    pairs = {}
    for row in completed:
        pairs.setdefault(row['pair_id'], {})[row['language']] = row
    differences = []
    for pair_id, variants in pairs.items():
        if 'da' in variants and 'en' in variants:
            da, en = variants['da']['route'], variants['en']['route']
            if da.get('tool') != en.get('tool') or (da.get('filters') or {}) != (en.get('filters') or {}):
                differences.append(pair_id)
    return {
        'cases': len(rows), 'completed': len(completed), 'errors': len(rows) - len(completed),
        'supported_schema_cases': len(supported),
        'unsupported_schema_cases': len(unsupported),
        'supported_tool_ok': sum(row.get('assessment', {}).get('tool_ok', False) for row in supported),
        'supported_route_filters_ok': sum(row.get('assessment', {}).get('route_filters_ok', False) for row in supported),
        'supported_applied_filters_ok': sum(row.get('assessment', {}).get('applied_filters_ok', False) for row in supported),
        'pair_differences': differences,
        'note': 'Unsupported schema cases are listed separately; they are not model failures in the supported-case score. Equal DA/EN outputs can still both be wrong.',
    }


def markdown_report(report):
    summary = report['summary']
    lines = ['# Router and filter evaluation', '',
             f"Mode: `{report['mode']}`. Model: `{report.get('model') or 'unknown'}`.", '',
             f"Supported-schema cases with expected route filters: **{summary['supported_route_filters_ok']}/{summary['supported_schema_cases']}**.",
             f"Unsupported-schema cases: {summary['unsupported_schema_cases']}. Errors: {summary['errors']}.", '',
             'This measures structured intent and isolated filtering. It does not score free-text search, ranking or generated answers.', '',
             '| Case | Schema | Tool | Expected route filters | Applied filters | Match / violation / unknown | Missing known matches |',
             '| --- | --- | --- | --- | --- | --- | --- |']
    for row in report['cases']:
        if 'assessment' not in row:
            lines.append(f"| {row['id']} | error | — | — | — | — | — |")
            continue
        a = row['assessment']; e = a['route_filter_execution']
        lines.append(f"| {row['id']} | {a['schema_status']} | {a['tool_ok']} | {a['route_filters_ok']} | {a['applied_filters_ok']} | {e['match']} / {e['violation']} / {e['unknown']} | {len(e['missing_ids'])} |")
    lines += ['', '## Original questions and traced transformations', '']
    for row in report['cases']:
        lines += [f"### {row['id']}", '', row['question'], '',
                  'Expected: `' + json.dumps(row['expected_filters'], ensure_ascii=False) + '`', '',
                  'Route: `' + json.dumps(row.get('route'), ensure_ascii=False) + '`', '']
        if 'assessment' in row:
            lines += ['Applied: `' + json.dumps(row['assessment']['applied_filters'], ensure_ascii=False) + '`', '']
    lines += ['## Limits', '',
              '- An empty result has undefined compliance, not a perfect score.',
              '- Empty or missing language metadata is unknown, not evidence that a language is absent.',
              '- Missing duration arguments are a schema gap until the tool contract changes.',
              '- The observed base router is not the upcoming fine-tuned model.',
              '- Snapshot, suite, code hashes, raw output and traces are stored in report.json.',
              '- Keep this evaluation separate from fine-tuning data; if these questions become training material, use a fresh held-out test.', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--model', help='Exact name of an already installed Ollama model')
    mode.add_argument('--replay', help='Replay a saved capture; makes no network/model calls')
    parser.add_argument('--cases', default=str(DEFAULT_CASES))
    parser.add_argument('--snapshot', required=True)
    parser.add_argument('--output', required=True, help='A new result directory')
    parser.add_argument('--host', default=load_yaml('llm.yaml')['host'])
    args = parser.parse_args()
    suite = json.loads(Path(args.cases).read_text())
    records = json.loads(Path(args.snapshot).read_text())
    output = Path(args.output)
    if (output / 'report.json').exists():
        parser.error('Result already exists; choose a new --output directory to preserve the previous run.')
    output.mkdir(parents=True, exist_ok=True)
    from models import decision
    builder = decision.DecisionModel.__new__(decision.DecisionModel)
    builder.template = load_template()
    report = {
        'suite': suite['id'], 'suite_sha256': file_hash(args.cases),
        'snapshot_sha256': file_hash(args.snapshot), 'snapshot_records': len(records),
        'created_utc': datetime.now(timezone.utc).isoformat(),
        'code_commit': subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip(),
        'code_dirty': bool(subprocess.run(['git', 'status', '--porcelain'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()),
        'code_sha256': {name: file_hash(ROOT / name) for name in ('eval/router_filters.py', 'eval/filters.py', 'models/decision.py', 'models/tool.py', 'models/query_builder.py', 'models/movie_query_template.xml', 'config/decision.yaml')},
        'mode': 'replay' if args.replay else 'live_router', 'cases': [],
    }
    if args.replay:
        saved = json.loads(Path(args.replay).read_text())
        captures = {row.get('question', row.get('query')): row for row in saved['cases']}
        report.update(model=saved.get('model'), model_digest=saved.get('model_digest'),
                      capture_sha256=file_hash(args.replay), finetuned=saved.get('finetuned'),
                      generation_options=saved.get('generation_options'), prompt_sha256=saved.get('prompt_sha256'))
        router = None
    else:
        from ollama import Client
        decision.client = Client(host=args.host, timeout=60)
        installed = {row['model']: row for row in decision.client.list()['models']}
        if args.model not in installed:
            parser.error(f'Model {args.model!r} is not installed. No download or fallback was started.')
        router = decision.DecisionModel(model=args.model, fallback=False)
        report.update(model=router.model, model_digest=installed[args.model].get('digest'), finetuned=router.finetuned,
                      model_host=args.host, generation_options={'temperature': 0, 'num_predict': router.num_predict, 'think': router.think},
                      prompt_sha256=hashlib.sha256(router.system_prompt.encode()).hexdigest(),
                      tools_sha256=hashlib.sha256(json.dumps(decision.TOOLS, sort_keys=True).encode()).hexdigest())
    for case in suite['cases']:
        row = dict(case)
        row['schema_status'] = 'unsupported' if set(case['expected_filters']) - set(builder.template) else 'supported'
        try:
            if args.replay:
                captured = captures[case['question']]
                expected = captured.get('expected_filters', captured.get('expected'))
                if expected != case['expected_filters']:
                    raise ValueError('Capture and suite have different expected filters')
                if 'error' in captured:
                    raise ValueError('Captured request failed: ' + str(captured['error']))
                row.update(route=captured['route'], trace=captured.get('trace'), seconds=captured.get('seconds'))
            else:
                trace = Trace(case['question']); start = time.perf_counter()
                row['route'] = router.route(case['question'], trace)
                trace.finish()
                row.update(trace=trace.record, seconds=time.perf_counter() - start)
            raw = next((step['data'].get('router_raw') for step in (row.get('trace') or {}).get('steps', []) if 'router_raw' in step['data']), None)
            row['model_decision_before_rules'] = builder._parse(raw) if raw is not None else None
            row['assessment'] = assess(case, row['route'], records, builder)
        except Exception as error:
            row['error'] = str(error)
        report['cases'].append(row)
        report['summary'] = summarize(report['cases'])
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + '\n')
    (output / 'report.md').write_text(markdown_report(report))
    print(json.dumps(report['summary'], indent=2))
    print('Report:', output / 'report.md')


if __name__ == '__main__':
    main()
