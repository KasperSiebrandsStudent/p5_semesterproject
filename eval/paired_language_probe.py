"""Record paired language probes of the unchanged, deployed orchestrator."""
import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import time
import urllib.request


def satisfies(row, filters):
    # Independent catalogue oracle: do not use the implementation being assessed.
    for key, value in filters.items():
        if key == 'source' and str(row.get('source_psm', '')).casefold() != value.casefold():
            return False
        if key in ('audio_language', 'subtitle_language'):
            field = 'audio_languages' if key == 'audio_language' else 'subtitle_languages'
            if value not in (row.get(field) or []):
                return False
        if key == 'max_duration_minutes':
            duration = row.get('duration_s')
            if not isinstance(duration, (int, float)) or duration > float(value) * 60:
                return False
    return True


def gpu_status(host):
    with urllib.request.urlopen(host + '/api/ps', timeout=10) as response:
        return [{key: model.get(key) for key in ('name', 'size', 'size_vram', 'context_length')}
                for model in json.load(response).get('models', [])]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--questions', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    cases = json.loads(args.questions.read_text())
    catalogue = source / 'data/psm/catalogue.jsonl'
    digest = hashlib.sha256(catalogue.read_bytes()).hexdigest()
    if digest != cases['catalogue_sha256']:
        raise ValueError('Question set and pinned catalogue do not match')
    rows = [json.loads(line) for line in catalogue.read_text().splitlines() if line.strip()]
    expected = {}
    for pair in cases['pairs']:
        title_rows = [row for row in rows if row.get('title', '').casefold() == pair.get('title', '').casefold()]
        eligible = [row for row in rows if satisfies(row, pair['filters'])
                    and (pair['kind'] not in ('title', 'title_details', 'empty_title') or row in title_rows)]
        expected[pair['id']] = {'matching_count':len(eligible), 'title_records':title_rows,
                                'eligible_title_ids':[row['id'] for row in eligible if row in title_rows]}
        if pair['kind'].startswith('empty') and eligible:
            raise ValueError('Negative test does not have an empty catalogue oracle')
    sys.path.insert(0, str(source))
    os.chdir(source)
    os.environ.update(DATA_BACKEND='local', CATALOG_FORMAT='psm-jsonl',
                      CATALOG_DIR=str(source / 'data/psm'), INDEX_DIR=str(source / 'data/indexes'),
                      MINIO_RELEASE='', RETRIEVAL_DENSE='false', DECISION_MODEL='functiongemma',
                      OLLAMA_HOST='http://172.24.198.45:11434', OLLAMA_MODEL='gpt-oss:20b')
    import orchestrator
    from retrieval.bm25 import BM25Search
    from models.decision import DecisionModel, FUNCTIONGEMMA_MODEL
    from models.llm import MODEL, HOST, client
    installed = {entry['model']:entry['digest'] for entry in client.list()['models']}
    if any(name not in installed for name in (MODEL, FUNCTIONGEMMA_MODEL)):
        raise ValueError('Required models are missing; no automatic pull')
    search = BM25Search()
    router = DecisionModel()
    orchestrator.PRINT_SEARCH = False

    class ObservedSearch:
        def __init__(self):
            self.hits = {}

        def search(self, *a, **kw):
            self.hits = search.search(*a, **kw)
            return self.hits

    observed = ObservedSearch()
    report = {'status':'running', 'started_at':datetime.now(timezone.utc).isoformat(),
              'worker':platform.node(), 'python':platform.python_version(),
              'source_commit':(source / 'SOURCE_COMMIT').read_text().strip(),
              'runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'question_sha256':hashlib.sha256(args.questions.read_bytes()).hexdigest(),
              'catalogue_sha256':digest, 'dataset':cases['dataset'], 'mode':'bm25',
              'models':{name:installed[name] for name in (MODEL, FUNCTIONGEMMA_MODEL)},
              'router_options':{'num_predict':96,'temperature':0},
              'generation_options':{'num_predict':30000,'temperature':0.3,'think':False},
              'gpu_before':gpu_status(HOST), 'oracle':expected, 'cases':[]}

    def save():
        temp = args.output / 'report.tmp'
        temp.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str))
        temp.replace(args.output / 'report.json')

    save()
    try:
        for number, pair in enumerate(cases['pairs'], 1):
            # Alternate which language runs first; fresh trace and no dialogue history each time.
            for language in (('da','en') if number % 2 else ('en','da')):
                key = pair['id'] + '_' + language
                case = {'id':key,'pair':pair['id'],'language':language,'query':pair[language],
                        'kind':pair['kind'],'expected':expected[pair['id']],
                        'expected_filters':pair['filters']}
                print(json.dumps({'event':'start','case':key,'query':case['query']},ensure_ascii=False),flush=True)
                output = io.StringIO()
                observed.hits = {}
                started = time.monotonic()
                try:
                    with contextlib.redirect_stdout(output):
                        trace = orchestrator.answer_query(case['query'],observed,router)
                    case['trace'] = trace.record
                    merged = {}
                    for step in trace.record['steps']:
                        merged.update(step['data'])
                    first = trace.record['steps'][0]['data']
                    route = first.get('route')
                    case['route'] = route if isinstance(route,dict) else {'tool':route,
                        'query':first.get('route_query'),'filters':first.get('route_filters') or {}}
                    case['router_raw'] = first.get('router_raw')
                    case['router_parsed'] = first.get('parsed')
                    case['router_overridden'] = first.get('overridden')
                    case['answer'] = merged.get('answer')
                    case['model_critic'] = merged.get('verdict')
                    case['cited'] = merged.get('cited',[])
                    case['invalid_citations'] = merged.get('invalid',[])
                    case['uncited_titles'] = merged.get('uncited',[])
                    case['merged'] = merged.get('merged',[])
                    fields = ('uid','title','description','source_psm','duration_s','audio_languages',
                              'subtitle_languages','categories','programme_url','availability_status',
                              'availability_evaluated_at','playback_tested')
                    case['retrieved'] = {provider:[{'score':score,**{k:row.get(k) for k in fields}}
                                                   for score,row in hits] for provider,hits in observed.hits.items()}
                    retrieved = [row for hits in case['retrieved'].values() for row in hits]
                    actual_filters = case['route'].get('filters') or {}
                    checks = {'search_route':case['route']['tool']=='search_db',
                              'requested_filters_exact':all(str(actual_filters.get(k,'')).casefold()==str(v).casefold()
                                                            for k,v in pair['filters'].items()),
                              'no_extra_filters':not (actual_filters.keys()-pair['filters'].keys()),
                              'retrieved_compliant':all(satisfies(row,pair['filters']) for row in retrieved),
                              'citation_ids_valid':not case['invalid_citations']}
                    if pair['kind'].startswith('empty'):
                        checks['correctly_empty'] = not retrieved and not case['cited']
                    elif pair['kind']!='playback_limit':
                        checks['has_results'] = bool(retrieved)
                        checks['has_answer'] = bool(case['answer'])
                        checks['cited_results'] = bool(case['cited']) and not case['uncited_titles']
                    if pair['kind'] in ('title','title_details'):
                        checks['expected_title_retrieved'] = bool(set(expected[pair['id']]['eligible_title_ids']) & {row['uid'] for row in retrieved})
                        checks['expected_title_cited'] = bool(set(expected[pair['id']]['eligible_title_ids']) & set(case['cited']))
                    if pair['kind']=='filters':
                        checks['filters_only_empty_query'] = not case['route'].get('query','').strip()
                    case['automatic_checks'] = checks
                    case['automatic_pass'] = all(checks.values()) if pair['kind']!='playback_limit' else None
                except Exception as error:
                    case.update(error=f'{type(error).__name__}: {error}',automatic_pass=False)
                case['wall_seconds'] = round(time.monotonic()-started,3)
                (args.output / (key+'.log')).write_text(output.getvalue())
                (args.output / (key+'.json')).write_text(json.dumps(case,ensure_ascii=False,indent=2,default=str))
                report['cases'].append(case)
                save()
                print(json.dumps({'event':'done','case':key,'seconds':case['wall_seconds'],
                                  'automatic_pass':case.get('automatic_pass'),
                                  'route':case.get('route'),'cited_count':len(case.get('cited',[]))},ensure_ascii=False),flush=True)
        report['status'] = 'completed'
        report['gpu_after'] = gpu_status(HOST)
        report['timing'] = {language:{'mean':statistics.mean(case['wall_seconds'] for case in report['cases'] if case['language']==language),
                                     'median':statistics.median(case['wall_seconds'] for case in report['cases'] if case['language']==language)}
                            for language in ('da','en')}
    finally:
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        if report['status']=='running':
            report['status']='interrupted'
        save()
    print(json.dumps({'status':report['status'],'case_count':len(report['cases']),'output':str(args.output)}),flush=True)


if __name__=='__main__':
    main()
