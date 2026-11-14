"""Run a frozen bilingual QA suite through the deployed UI worker.

Reports automatic contract checks separately from unjudged semantic quality.
No UI restart, collection creation, source harvest or publication is performed.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request
from uuid import uuid4


NUMERIC = {'max_duration_minutes', 'max_age_rating'}
FIELDS = {'source', 'audio_language', 'subtitle_language', *NUMERIC}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def numeric(value):
    if isinstance(value, bool):
        raise ValueError('Boolean is not a numeric constraint')
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError('Invalid numeric constraint')
    return number


def canonical(filters):
    return {k: numeric(v) if k in NUMERIC else v for k, v in filters.items()
            if not (k == 'content_scope' and v == 'vod')}


def satisfies(row, filters):
    """Independent oracle; do not use production search/matches for grading."""
    for key, value in filters.items():
        if key not in FIELDS:
            raise ValueError('Unsupported QA filter: '+key)
        if key == 'source' and row.get('source_psm') != value:
            return False
        if key in ('audio_language', 'subtitle_language'):
            field = 'audio_languages' if key == 'audio_language' else 'subtitle_languages'
            if value not in (row.get(field) or []):
                return False
        if key in NUMERIC:
            field, multiplier = ('duration_s', 60) if key == 'max_duration_minutes' else ('age_min', 1)
            actual = row.get(field)
            if not isinstance(actual, (int, float)) or isinstance(actual, bool):
                return False
            if not math.isfinite(actual) or actual < 0 or actual > numeric(value)*multiplier:
                return False
    return True


def validate_suite(suite):
    if suite.get('schema_version') != 1 or suite.get('languages') != ['da', 'en']:
        raise ValueError('Unsupported suite schema/languages')
    pairs = suite['pairs']
    if len(pairs) != suite['pair_count'] or len(pairs)*2 != suite['question_count']:
        raise ValueError('Question counts do not match')
    if len({p['id'] for p in pairs}) != len(pairs):
        raise ValueError('Duplicate pair ID')
    for pair in pairs:
        if not all(isinstance(pair[l], str) and pair[l].strip() for l in suite['languages']):
            raise ValueError('Missing question')
        expected = pair['expected']
        if expected['answer_language_by_variant'] != {'da':'da','en':'en'}:
            raise ValueError('Unexpected language contract')
        if set(expected['filters'])-FIELDS:
            raise ValueError('Unsupported expected filters')
        canonical(expected['filters'])


def build_oracles(suite, rows, display_title):
    result = {}
    lookup = {row['uid']: row for row in rows}
    for pair in suite['pairs']:
        expected, reference = pair['expected'], pair['reference_fixture']
        eligible = [row for row in rows if satisfies(row, expected['filters'])]
        old_count = reference.get('metadata_eligible_count')
        if old_count is not None and len(eligible) != old_count:
            raise ValueError('Pinned catalogue count drift: '+pair['id'])
        targets = expected.get('must_retrieve_any_of', [])
        if any(uid not in lookup or not satisfies(lookup[uid], expected['filters']) for uid in targets):
            raise ValueError('Known title fixture missing/noncompliant: '+pair['id'])
        if any(lookup[targets[0]].get(k) != v for k,v in reference.get('expected_facts', {}).items()):
            raise ValueError('Known metadata fixture drift: '+pair['id'])
        title_matches = [row['uid'] for row in eligible
                         if expected.get('title') and display_title(row).casefold() == expected['title'].casefold()]
        if pair['kind'] == 'absent_title' and title_matches:
            raise ValueError('Negative title fixture exists: '+pair['id'])
        if targets and not set(targets) & set(title_matches):
            raise ValueError('Title and target UID do not agree: '+pair['id'])
        result[pair['id']] = {'metadata_eligible_count':len(eligible),
            'title_match_uids':title_matches, 'target_uids':targets,
            'exact_title_absence_verified':not title_matches if pair['kind']=='absent_title' else None,
            'semantic_relevance_status':'unjudged' if pair.get('manual_review') else 'not_applicable'}
    return result


def assess(pair, language, result, oracle, question, code_commit, lookup, backend):
    expected = pair['expected']
    route = result.get('route') if isinstance(result.get('route'), dict) else {}
    actual = canonical(route.get('filters') or {})
    wanted = canonical(expected['filters'])
    programmes = result.get('programmes') or []
    cited = result.get('checks', {}).get('cited') or []
    events = {e['id']:e['data'] for e in result.get('request_trace', {}).get('events', [])}
    checks = {
        'execution_succeeded':True,
        'original_input_preserved':result.get('question') == question,
        'code_pinned':result.get('metadata', {}).get('commit') == code_commit,
        'backend_pinned':result.get('backend') == backend,
        'expected_route':route.get('tool') == expected['tool'],
        'expected_filters':all(actual.get(k) == v for k,v in wanted.items()),
        'no_extra_filters':not (actual.keys()-wanted.keys()),
        'selected_answer_language':result.get('language', {}).get('answer_language') == language,
        'catalogue_ids_known':all(p.get('uid') in lookup for p in programmes),
        'records_meet_constraints':all(p.get('uid') in lookup and satisfies(lookup[p['uid']], wanted) for p in programmes),
        'citation_ids_valid':not result.get('checks', {}).get('invalid') and not result.get('checks', {}).get('uncited')
                             and set(cited).issubset({p.get('uid') for p in programmes}),
        'no_visible_internal_citations':not re.search(r'【P\d+】|\[P\d+\]', result.get('answer','')),
        'trace_original_input':events.get('original', {}).get('question') == question,
        'trace_route_matches':events.get('applied-route', {}).get('tool') == route.get('tool')
                             and events.get('applied-route', {}).get('query') == route.get('query'),
    }
    if expected['tool'] == 'llm_answer':
        checks.update(nonempty_answer=bool(result.get('answer')), no_catalogue_results=not programmes,
                      no_database_trace='database-request' not in events)
    else:
        query = route.get('query') or ''
        database = events.get('database-request', {})
        checks.update(trace_database_input=bool(database) and database.get('query','').strip() == query.strip(),
                      trace_database_filters=bool(database) and canonical(database.get('filters') or {}) == actual)
        if expected['query_requirement'] == 'empty':
            checks['filter_only_empty_query'] = not query.strip()
        if expected['query_requirement'] == 'preserve_requested_title':
            checks['requested_title_preserved'] = expected['title'].casefold() in query.casefold()
        if backend == 'qdrant-hybrid' and query.strip():
            checks['trace_embedding_input'] = events.get('embedding-input', {}).get('texts') == [query.strip()]
        else:
            checks['embedding_not_used'] = 'embedding-input' not in events
        if pair['kind'] == 'filters':
            if oracle['metadata_eligible_count'] == 0:
                checks['correct_empty_result'] = not programmes and not cited
            else:
                checks.update(nonempty_results=bool(programmes),nonempty_answer=bool(result.get('answer')),
                              answer_cites_source=bool(cited))
        targets = set(oracle['target_uids'])
        if targets:
            checks.update(known_title_retrieved=bool(targets & {p['uid'] for p in programmes}),
                          known_title_cited=bool(targets & set(cited)))
        if pair['kind'] == 'absent_title':
            checks['no_substitute_recommendations'] = not cited
        if result.get('answer'):
            checks['trace_answer_input'] = events.get('answer-input', {}).get('question') == question
    manual = {'actual_prose_language':{'status':'pending','expected':language},
              'source_supported_claims':{'status':'pending'}}
    if pair.get('manual_review'):
        manual['topic_relevance'] = {'status':'pending','judgments':pair['manual_review'].get('judgments',[])}
    if pair['kind'] in ('title_facts','playback_limit','absent_title'):
        manual['answer_behaviour'] = {'status':'pending','requirement':expected['answer_behaviour']}
    if not result.get('answer'):
        for name in ('actual_prose_language','source_supported_claims'):
            manual[name]['status'] = 'not_applicable_no_generated_prose'
    return checks, manual


def summary(cases):
    return {'completed':len(cases), 'execution_errors':sum(bool(c.get('error')) for c in cases),
            'automatic_checks_failed':dict(Counter(k for c in cases for k,v in c['checks'].items() if not v)),
            'cases_with_automatic_issues':sum(not all(c['checks'].values()) for c in cases),
            'manual_review_pending':sum(any(v['status']=='pending' for v in c['manual_review'].values()) for c in cases)}


def api(url):
    with urllib.request.urlopen(url, timeout=20) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--code', type=Path, required=True)
    parser.add_argument('--deployment', type=Path, required=True)
    parser.add_argument('--questions', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--runner-commit', required=True)
    parser.add_argument('--backend', choices=('bm25','qdrant-hybrid'), default='qdrant-hybrid')
    parser.add_argument('--timeout', type=int, default=240)
    args = parser.parse_args()
    code, deployment = args.code.resolve(), args.deployment.resolve()
    metadata = json.loads((deployment/'deployment.json').read_text())
    suite = json.loads(args.questions.read_text())
    validate_suite(suite)
    if code.name != metadata['commit']:
        raise ValueError('Code/deployment commit mismatch')
    if metadata['release'] != suite['reference_catalogue']['source_release']:
        raise ValueError('Question suite is pinned to another catalogue release')
    if not re.fullmatch(r'[0-9a-f]{40}', args.runner_commit):
        raise ValueError('Expected a full runner Git commit')
    sys.path.insert(0,str(code))
    from data.psm import read_catalogue
    from data.presentation import title_parts
    from config import load_yaml
    catalogue = deployment/'source/dataset/catalogue.jsonl'
    providers = read_catalogue(catalogue)
    if {k:len(v) for k,v in providers.items()} != metadata['counts']:
        raise ValueError('Catalogue/deployment counts mismatch')
    rows = [r for source in providers.values() for r in source]
    lookup = {r['uid']:r for r in rows}
    oracles = build_oracles(suite, rows, lambda row:title_parts(row)['title'])
    host = 'http://172.24.198.45:11434'
    tags = api(host+'/api/tags')
    required = ('bge-m3:latest','functiongemma:latest','gpt-oss:20b')
    installed = {m['name']:m['digest'] for m in tags['models']}
    models = {name:installed[name] for name in required}
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    report = {'status':'running','started_at':datetime.now(timezone.utc).isoformat(),
              'suite_id':suite['id'],'suite_revision':suite.get('revision'),
              'question_set_sha256':sha256(args.questions), 'questions':suite['pairs'],
              'runner_commit':args.runner_commit,'runner_sha256':sha256(__file__),
              'code_commit':metadata['commit'],'catalogue_release':metadata['release'],
              'catalogue_sha256':sha256(catalogue),'counts':metadata['counts'],
              'models':models,'model_tags_before':tags,
              'model_options':{'llm':load_yaml('llm.yaml'),'decision':load_yaml('decision.yaml')},
              'gpu_before':api(host+'/api/ps'), 'backend':args.backend,
              'translation_requested':False,'expected_cases':suite['question_count'],
              'oracles':oracles,'cases':[], 'live_service_changed':False,
              'limitations':['Development regression suite; not held out.',
                             'Automatic contract checks are not semantic relevance or full factual accuracy.',
                             'Selected language code is distinct from actual generated prose.',
                             'Sequential single-run timings on shared models are not a controlled benchmark.']}
    def save():
        report['summary'] = summary(report['cases'])
        temporary = args.output/'report.tmp'
        temporary.write_text(json.dumps(report,ensure_ascii=False,indent=2))
        temporary.replace(args.output/'report.json')
    save()
    env = {k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','LC_ALL')}
    env['PYTHONPATH'] = str(code)
    try:
        for number,pair in enumerate(suite['pairs']):
            for language in (('da','en') if number%2==0 else ('en','da')):
                case_id = pair['id']+'-'+language
                question = pair[language]
                job = args.output/uuid4().hex
                job.mkdir(mode=0o700)
                (job/'request.json').write_text(json.dumps({'question':question,'backend':args.backend},ensure_ascii=False))
                case = {'id':case_id,'pair':pair['id'],'language':language,'question':question,'request_id':job.name}
                started = time.monotonic()
                print(json.dumps({'event':'start','case':case_id,'request_id':job.name}),flush=True)
                try:
                    with (job/'worker.log').open('w') as log:
                        subprocess.run([sys.executable,'-u','-m','webui.worker',str(deployment),str(job)],
                                       cwd=job,env=env,stdout=log,stderr=log,timeout=args.timeout,check=True)
                    result = json.loads((job/'result.json').read_text())
                    case['result'] = result
                    case['checks'],case['manual_review'] = assess(pair,language,result,oracles[pair['id']],
                                                               question,metadata['commit'],lookup,args.backend)
                except Exception as error:
                    case.update(error=repr(error),checks={'execution_succeeded':False},manual_review={})
                case['worker_wall_seconds'] = round(time.monotonic()-started,4)
                report['cases'].append(case)
                save()
                print(json.dumps({'event':'done','case':case_id,'completed':len(report['cases']),
                                  'failed':[k for k,v in case['checks'].items() if not v],'error':case.get('error')}),flush=True)
        after = api(host+'/api/tags')
        report['model_tags_after'] = after
        end_models = {m['name']:m['digest'] for m in after['models']}
        report['model_digests_unchanged'] = all(end_models.get(k)==v for k,v in models.items())
        report['gpu_after'] = api(host+'/api/ps')
        report['status'] = 'completed_with_issues' if report['summary']['cases_with_automatic_issues'] else 'completed_pending_manual_review'
        if not report['model_digests_unchanged']:
            report['status'] = 'completed_model_drift_requires_review'
    except BaseException as error:
        report.update(status='interrupted',fatal_error=repr(error))
        raise
    finally:
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        save()


if __name__ == '__main__':
    main()
