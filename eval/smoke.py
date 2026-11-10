"""Small live test of an approved daily release and the actual query pipeline."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path


def cases_for(programmes, per_source=10):
    cases = []
    for provider in ('3cat', 'ard'):
        rows = sorted(programmes[provider], key=lambda row: row['uid'])
        titles = Counter(row.get('title', '').casefold() for row in rows)
        selected = [row for row in rows if 4 <= len(row.get('title', '')) <= 100
                    and titles[row['title'].casefold()] == 1][:per_source]
        if len(selected) != per_source:
            raise ValueError(f'Not enough distinct {provider} titles for the requested sample')
        for row in selected:
            cases.append({'query': f'Find the programme titled {json.dumps(row["title"], ensure_ascii=False)} from {provider}.',
                          'tool': 'search_db', 'expected_uid': row['uid'],
                          'filters': {'source': provider}})
        for key, field, phrase in (
            ('audio_language', 'audio_languages', 'audio'),
            ('subtitle_language', 'subtitle_languages', 'subtitles'),
        ):
            row = next((row for row in rows if row.get(field)), None)
            if row:
                language = row[field][0]
                cases.append({'query': f'Find programmes from {provider} with {language} {phrase}.',
                              'tool': 'search_db', 'filters': {'source': provider, key: language}})
        if any(isinstance(row.get('duration_s'), (int, float)) and 0 < row['duration_s'] <= 1800 for row in rows):
            cases.append({'query': f'Find programmes from {provider} under 30 minutes.',
                          'tool': 'search_db', 'filters': {'source': provider, 'max_duration_minutes': '30'}})
    cases.append({'query': 'hi', 'tool': 'llm_answer', 'filters': {}})
    return cases


class ObservedSearch:
    """Capture the real search results without changing ranking or filters."""
    def __init__(self, search):
        self.searcher = search
        self.hits = {}

    def search(self, *args, **kwargs):
        self.hits = self.searcher.search(*args, **kwargs)
        return self.hits


def check_trace(case, trace, hits, template):
    from models.query_builder import matches
    record = trace.record
    first = record['steps'][0]['data']
    route = first.get('route')
    tool = route.get('tool') if isinstance(route, dict) else route
    filters = route.get('filters', {}) if isinstance(route, dict) else first.get('route_filters') or {}
    data = {}
    for step in record['steps']:
        data.update(step['data'])
    checks = {'expected_route': tool == case['tool'],
              'nonempty_answer': bool(str(data.get('answer', '')).strip()),
              'generation_completed': 'llm_answer_done' in record['marks']}
    if case['tool'] == 'search_db':
        rows = [row for source in hits.values() for _, row in source]
        checks.update(search_completed='database_search_done' in record['marks'],
                      nonempty_results=bool(rows),
                      requested_filters_extracted=all(key in filters for key in case['filters']),
                      retrieved_rows_satisfy_request=bool(rows) and all(
                          matches(row, template[key], value) for row in rows for key, value in case['filters'].items()),
                      valid_citations=bool(data.get('cited')) and not data.get('invalid') and not data.get('uncited'))
        if case.get('expected_uid'):
            checks['expected_title_retrieved'] = case['expected_uid'] in {row['uid'] for row in rows}
            checks['expected_title_cited'] = case['expected_uid'] in data.get('cited', [])
    else:
        checks['no_database_search'] = 'database_search_done' not in record['marks']
    return checks, data.get('verdict')


def run(output, expected_release, per_source=10):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    report = {'status': 'running', 'started_at': datetime.now(timezone.utc).isoformat(),
              'expected_release': expected_release, 'git_commit': os.getenv('GIT_COMMIT'),
              'mode': 'bm25', 'per_source': per_source, 'cases': []}

    def save():
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str))

    try:
        required = {'DATA_BACKEND': 'minio', 'CATALOG_FORMAT': 'psm-jsonl',
                    'MINIO_RELEASE': 'psm-daily', 'RETRIEVAL_DENSE': 'false'}
        if any(os.getenv(key) != value for key, value in required.items()):
            raise ValueError('Smoke test requires the approved MinIO daily BM25 release')
        from retrieval.bm25 import BM25Search
        search = BM25Search()
        report['release'] = search.release
        if not search.release or search.release['release'] != expected_release:
            raise ValueError('Active release does not match the successful refresh being tested')
        # Resolve current once through BM25Search; all cases use these pinned indexes.
        cases = cases_for(search.programmes, per_source)
        report['sample_ids'] = [case['expected_uid'] for case in cases if case.get('expected_uid')]
        (output / 'release.json').write_text(json.dumps(search.release, indent=2))
        os.environ['MINIO_DATASET'] = search.release['dataset']
        from models.llm import MODEL, client
        from models.decision import DecisionModel, FUNCTIONGEMMA_MODEL
        installed = {entry['model']: entry['digest'] for entry in client.list()['models']}
        if any(model not in installed for model in (MODEL, FUNCTIONGEMMA_MODEL)):
            raise ValueError('Required models are not installed; ask the model operator to prepare them')
        report['models'] = {model: installed[model] for model in (MODEL, FUNCTIONGEMMA_MODEL)}
        from models.query_builder import load_template
        import orchestrator
        orchestrator.PRINT_SEARCH = False
        router = DecisionModel()
        template = load_template()
        observed = ObservedSearch(search)
        save()
        for number, case in enumerate(cases, 1):
            observed.hits = {}
            item = {'number': number, **case}
            print(f'SMOKE {number}/{len(cases)}: {case["query"]}', flush=True)
            try:
                trace = orchestrator.answer_query(case['query'], observed, router)
                item['checks'], item['critic_verdict'] = check_trace(case, trace, observed.hits, template)
                item['passed'] = all(item['checks'].values())
                item['seconds'] = trace.record['timing']['total_seconds']
                item['trace'] = f'trace_{number:03d}.json'
                (output / item['trace']).write_text(json.dumps(trace.record, ensure_ascii=False, indent=2, default=str))
            except Exception as error:
                item.update(passed=False, error=f'{type(error).__name__}: {error}')
            report['cases'].append(item)
            save()
        report['status'] = 'passed' if all(item['passed'] for item in report['cases']) else 'failed'
        report['passed_cases'] = sum(item['passed'] for item in report['cases'])
        return report['status'] == 'passed'
    except Exception as error:
        report.update(status='failed', error=f'{type(error).__name__}: {error}')
        raise
    finally:
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        save()
        print(json.dumps({'status': report['status'], 'report': str(output / 'report.json')}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--expected-release', required=True)
    args = parser.parse_args()
    raise SystemExit(0 if run(args.output, args.expected_release) else 1)


if __name__ == '__main__':
    main()
