"""Generate a standalone JSON/Markdown filter audit without starting the chat or models.

python -m eval.filter_audit_report --input eval/cases/filter_audit_v1.json --output /tmp/filter-audit
"""
import argparse
import hashlib
import json
from pathlib import Path

from eval.filter_audit import evaluate_filters


def _percent(value):
    return 'not evaluated' if value is None else f'{value:.2%}'


def run_report(document):
    rows = []
    for case in document['cases']:
        audit = evaluate_filters(case['records'], case['applied_filters'], case.get('expected_filters'),
                                 known_match_uids=case.get('known_match_uids'),
                                 scope=case.get('scope', 'provided_records'))
        rows.append({'id': case['id'], 'question': case.get('question'), **audit})
    return {'title': document.get('title', 'Filter audit prototype'),
            'scope': 'Offline audit of supplied records and independently provided expectations',
            'reference': document.get('reference'),
            'cases': rows}


def markdown(report):
    lines = ['# Filter audit prototype', '',
             'Expected requirements are explicit evaluation data, never inferred from the router.', '',
             '| Case | Pool | Applied verified | Expected verified | Match / violation / unknown |',
             '| --- | --- | ---: | ---: | --- |']
    for case in report['cases']:
        expected = case['expected']
        counts = expected.get('counts')
        text = (' / '.join(str(counts[key]) for key in ('match', 'violation', 'unknown'))
                if counts is not None else expected['status'])
        name = str(case['id']).replace('|', '\\|').replace('\n', ' ')
        scope = str(case['scope']).replace('|', '\\|').replace('\n', ' ')
        lines.append(f"| {name} | {scope} | {_percent(case['applied']['verified_share'])} | "
                     f"{_percent(expected.get('verified_share'))} | {text} |")
    lines += ['', 'Match means support in the supplied metadata, not independent verification of the broadcast.',
              'Unknown metadata is separate from a known mismatch. A known mismatch takes precedence at row level; field-level unknowns are retained.',
              'Invalid filter plans and absent expected requirements receive no compliance score.',
              'Known-match recall refers only to the explicit snapshot-scoped UID list and the supplied pool.', '']
    for case in report['cases']:
        lines += [f"## {case['id']}", '',
                  f"Applied status: {case['applied']['status']}. Expected status: {case['expected']['status']}.", '',
                  'Filter changes:', '```json', json.dumps(case['filter_changes'], ensure_ascii=False, indent=2), '```', '',
                  'Known-match recall:', '```json', json.dumps(case['known_match_recall'], ensure_ascii=False, indent=2), '```', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if (args.output / 'report.json').exists():
        parser.error('Report already exists; choose a new output directory')
    report = run_report(json.loads(args.input.read_text()))
    report['input_sha256'] = hashlib.sha256(args.input.read_bytes()).hexdigest()
    report['code_sha256'] = hashlib.sha256(Path(__file__).with_name('filter_audit.py').read_bytes()).hexdigest()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    (args.output / 'RESULTATER.md').write_text(markdown(report))
    print(f"Saved {len(report['cases'])} offline filter audits to {args.output}")


if __name__ == '__main__':
    main()
