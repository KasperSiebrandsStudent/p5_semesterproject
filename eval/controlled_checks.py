"""Run with python -m eval.controlled_checks --snapshot records.json --output results.

Template-controlled cases, not an end-to-end LLM or routing benchmark.
"""
import sys,json,hashlib,collections,time,argparse
from pathlib import Path
from urllib.request import Request,urlopen

from eval.filters import filter_status,filter_metrics,compare_filters
from eval.lookup import check_facts
from eval.semantics import score_answer
from models.decision import DecisionModel
from models.query_builder import load_template,matches
parser=argparse.ArgumentParser(description='Controlled filter and semantic evaluation; does not change the database.')
parser.add_argument('--snapshot', required=True, help='JSON list of payloads with audit_point_id')
parser.add_argument('--output', required=True)
parser.add_argument('--host', default='http://172.24.198.45:11434')
parser.add_argument('--image', default='unknown')
args=parser.parse_args()
root=Path(args.output);root.mkdir(parents=True,exist_ok=True)
raw=['unknown',Path(args.snapshot).read_text()]
records=json.loads(raw[1]); snapshot=root/'runtime-snapshot.json';snapshot.write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n')
manifest={'evaluated_at':time.strftime('%Y-%m-%d %H:%M:%S%z'),'host':'daki-worker-2','image':args.image,'records':len(records),'sources':dict(collections.Counter(r['source'] for r in records)),'snapshot_sha256':hashlib.sha256(snapshot.read_bytes()).hexdigest(),'code_base':'70dc75b','working_copy':'evaluation-lookup-tracing (uncommitted changes)','runtime_is_not_working_copy':True}
(root/'snapshot-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
model=DecisionModel.__new__(DecisionModel);model.template=load_template()
reports=[]
for source,language in [('3cat','ca'),('ard','de')]:
    for extra in [{},{'audio_language':language},{'subtitle_language':'en'},{'max_duration_minutes':90}]:
        wanted={'source':source,**extra}
        filled=model.build_filled('',wanted)
        applied={spec.tag:value for spec,value in filled if spec.get('mode')!='search'}
        # All candidates and no top-k: isolate filter execution from retrieval/ranking.
        returned=[r for r in records if all(matches(r,spec,value) for spec,value in filled)]
        expected=[r['id'] for r in records if filter_status(r,wanted)['status']=='match']
        reports.append({'requested':wanted,'applied':applied,'routing_model_called':False,
                        'interpretation_check':compare_filters(wanted,applied),
                        'execution':filter_metrics(returned,wanted,expected)})
(root/'filter-controls.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2)+'\n')

class Encoder:
    def __init__(self): self.calls=[]
    def encode(self,texts):
        start=time.perf_counter()
        req=Request(args.host.rstrip('/')+'/api/embed',data=json.dumps({'model':'bge-m3','input':texts}).encode(),headers={'Content-Type':'application/json'})
        with urlopen(req,timeout=90) as response: data=json.load(response)
        self.calls.append({'seconds':time.perf_counter()-start,'texts':texts,'model':data.get('model')})
        return data['embeddings']
# Gather all inputs first so the actual model is called in one batch.
class Collector:
    def __init__(self):self.texts=[]
    def encode(self,texts):
        self.texts.extend(texts);return [[1,0] for _ in texts]
cases=[];collector=Collector()
for source in ('3cat','ard'):
    movie=next(r for r in records if r['source']==source and r.get('description') and r.get('duration'))
    movie=dict(movie,source_id=movie['id'],uid=source.upper()+':'+str(movie['audit_point_id']))
    unrelated=next(r for r in records if r['source']!=source and r.get('description'))
    minutes=movie['duration']/60
    for name,answer,value in [
        ('correct_english',f"{movie['title']} lasts {minutes:g} minutes. [{movie['uid']}]",movie['duration']),
        ('correct_danish',f"{movie['title']} varer {minutes:g} minutter. [{movie['uid']}]",movie['duration']),
        ('paraphrase_english',f"The running time of {movie['title']} is {minutes:g} minutes [{movie['uid']}].",movie['duration']),
        ('wrong_duration',f"{movie['title']} lasts {minutes+30:g} minutes. [{movie['uid']}]",movie['duration']+1800),
        ('source_description',f"{movie['description']} [{movie['uid']}]",None),
        ('wrong_source_description',f"{unrelated['description']} [{movie['uid']}]",None)]:
        case={'source':source,'variant':name,'answer':answer,'movie':movie}
        case['structured_fact_check']=check_facts([{'uid':movie['uid'],'field':'duration','value':value}],[{'movie':movie}]) if value is not None else []
        score_answer(answer,[{'movie':movie}],collector)
        cases.append(case)
encoder=Encoder(); vectors=encoder.encode(collector.texts)
class Replay:
    def __init__(self):self.pos=0
    def encode(self,texts):
        value=vectors[self.pos:self.pos+len(texts)];self.pos+=len(texts);return value
replay=Replay()
for case in cases:
    case['semantic_scores']=score_answer(case['answer'],[{'movie':case['movie']}],replay)
result={'manifest':manifest,'method':'Template-controlled answers, not generated LLM answers. Real BGE-M3 embeddings. No calibrated pass threshold. Structured duration claim labels are supplied by the experiment, not extracted from answer prose.','embedding_calls':encoder.calls,'cases':cases}
(root/'semantic-controls.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'snapshot':manifest,'filter_controls':len(reports),'missing_applied_filters':sum(bool(r['interpretation_check']['missing_or_changed']) for r in reports),'embedding_seconds':encoder.calls[0]['seconds'],'scores':[(c['source'],c['variant'],c['semantic_scores'][0]['score']) for c in cases]},ensure_ascii=False,indent=2))
