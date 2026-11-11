"""Direct title/filter acceptance and bilingual probes, independent of routing."""
import argparse
import json
from pathlib import Path
import statistics
from urllib.error import HTTPError

from models.query_builder import matches, run_query
from retrieval.catalogue_search import request_to_filled, format_results
from retrieval.qdrant_search import QdrantHybridSearch


def evaluate(search):
    cases, timings = [], []
    for provider, rows in search.rows.items():
        selected = [r for r in sorted(rows, key=lambda r:r['uid']) if r.get('title')][:10]
        for row in selected:
            request={'query':row['title'],'filters':{'source':provider}}
            result=search.search_request(request)
            timings.append(search.last_query['elapsed_seconds'])
            passed=any(r['title']==row['title'] for _,r in result[provider]) and not result['ard' if provider=='3cat' else '3cat']
            cases.append({'kind':'title','source':provider,'query':row['title'],'passed':passed})
        # Build compound filter cases from actual known metadata, not guessed values.
        for name, field in [('audio_language','audio_languages'),('subtitle_language','subtitle_languages')]:
            row=next((r for r in rows if r.get(field) and r.get('title')),None)
            if row is None:
                raise ValueError('Missing source filter fixture')
            request={'query':row['title'],'filters':{'source':provider,name:row[field][0]}}
            result=search.search_request(request)
            checked=request_to_filled(request)
            passed=bool(result[provider]) and all(matches(r,s,v) for hits in result.values() for _,r in hits for s,v in checked)
            cases.append({'kind':name,'source':provider,'passed':passed,'request':request})
        row=next(r for r in rows if r.get('title') and r.get('duration_s') is not None)
        request={'query':row['title'],'filters':{'source':provider,'max_duration_minutes':row['duration_s']/60}}
        result=search.search_request(request);checked=request_to_filled(request)
        cases.append({'kind':'duration','source':provider,'passed':bool(result[provider]) and
                      all(matches(r,s,v) for hits in result.values() for _,r in hits for s,v in checked)})
    result=search.search_request({'query':'nature','filters':{'audio_language':'zz'}})
    cases.append({'kind':'no_match_language','passed':not any(result.values())})
    queries=['nature documentaries','naturdokumentarer','programmes about European history',
             'programmer om europæisk historie','news about climate change','nyheder om klimaforandringer']
    probes=[]
    for query in queries:
        result=search.search_request({'query':query})
        probes.append({'query':query,'results':json.loads('['+','.join(format_results(result).splitlines())+']'),
                       'trace':search.last_query})
    ordered=sorted(timings)
    report={'status':'passed' if all(c['passed'] for c in cases) else 'failed',
            'passed':sum(c['passed'] for c in cases),'total':len(cases),'cases':cases,
            'title_recall_at_5':sum(c['passed'] for c in cases if c['kind']=='title')/20,
            'warm_title_retrieval_p50_seconds':statistics.median(timings[1:]),
            'title_retrieval_p95_seconds':ordered[min(len(ordered)-1,int(len(ordered)*.95))],
            'source_release':search.release['release'],'collection':search.manifest['collection'],
            'natural_language_routing_tested':False,'semantic_relevance_judged':False,
            'bilingual_probes':probes}
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    report=evaluate(QdrantHybridSearch(args.manifest))
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k not in ('cases','bilingual_probes')}))
    if report['status']!='passed': raise SystemExit(1)


if __name__=='__main__': main()
