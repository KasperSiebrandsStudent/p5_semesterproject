"""Run controlled structured fact checks against frozen source fixtures.

    python -m eval.fact_checks --output results/facts-1

This is a regression check of lookup, not automatic fact extraction or live
verification of the broadcasters. No model or network calls are made.
"""
import argparse
import hashlib
import json
from pathlib import Path

from config import ROOT
from eval.lookup import check_facts
from eval.tracing import Trace


def run_suite(suite):
    entries = [{'movie': record} for record in suite['fixtures']]
    trace = Trace('Controlled metadata fact checks: ' + suite['id'])
    trace.record['reference_snapshot_sha256'] = suite['reference_snapshot_sha256']
    rows = []
    for case in suite['cases']:
        trace.step('Structured fact lookup')
        result = check_facts([case['claim']], entries)[0]
        row = dict(case, result=result, passed=result['verdict'] == case['expected_verdict'])
        trace.add(case_id=case['id'], claim=case['claim'], lookup_result=result,
                  expected_verdict=case['expected_verdict'], passed=row['passed'])
        rows.append(row)
    trace.finish()
    trace.record['evidence'] = suite['fixtures']
    return {'suite': suite['id'], 'cases': rows,
            'summary': {'cases': len(rows), 'passed': sum(row['passed'] for row in rows),
                        'supported': sum(row['result']['verdict'] == 'supported' for row in rows),
                        'contradicted': sum(row['result']['verdict'] == 'contradicted' for row in rows),
                        'unknown': sum(row['result']['verdict'] == 'unknown' for row in rows)},
            'trace': trace.record,
            'scope': 'Structured claims supplied by evaluator, not extracted from generated answers.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', default=str(ROOT / 'eval/cases/metadata_facts_v1.json'))
    parser.add_argument('--output', required=True, help='A new result directory')
    args = parser.parse_args()
    output = Path(args.output)
    if (output / 'report.json').exists():
        parser.error('Result already exists; choose a new output directory.')
    suite = json.loads(Path(args.cases).read_text())
    report = run_suite(suite)
    report['suite_sha256'] = hashlib.sha256(Path(args.cases).read_bytes()).hexdigest()
    report['code_sha256'] = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                             for name in ('eval/fact_checks.py', 'eval/lookup.py')}
    output.mkdir(parents=True, exist_ok=True)
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    lines = ['# Kontrollerede faktaopslag', '',
             f"Bestået: **{report['summary']['passed']}/{report['summary']['cases']}**.", '',
             'Dette tester eksplicitte metadatapåstande og lookup. Der udtrækkes ikke automatisk fakta fra LLM-svar.', '',
             '| Case | Felt | Forventet | Resultat | Begrundelse |', '| --- | --- | --- | --- | --- |']
    for row in report['cases']:
        lines.append(f"| {row['id']} | {row['claim']['field']} | {row['expected_verdict']} | {row['result']['verdict']} | {row['result']['reason']} |")
    lines += ['', 'Kildebelæg, native ID, det kontrollerede felt og trace findes i report.json.',
              'En modsigelse gælder den angivne metadata. Det er ikke en uafhængig undersøgelse af selve udsendelsen.', '']
    (output / 'report.md').write_text('\n'.join(lines))
    print(json.dumps(report['summary'], indent=2))
    if report['summary']['passed'] != report['summary']['cases']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
