#!/usr/bin/env python3
"""Sequential media-metadata enrichment with exact, source-backed ID checks.

No playback, subtitle files, guessed IDs or programme-info calls. Every accepted
response must echo the video ID and match all three CRID components.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import html
import http.client
import json
from pathlib import Path
import os
import re
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(os.environ['P5_REFRESH_ROOT'])
BASE = ROOT/'raw/3cat'
LANGUAGES = {'PU_CATALA':'ca','PU_CASTELLA':'es','PU_ANGLES':'en','PU_FRANCES':'fr',
             'PU_ALEMANY':'de','PU_ALEMA':'de','PU_ITALIA':'it','PU_PORTUGUES':'pt',
             'PU_ARANES':'oc'}
MEDIA_CONNECTION = None


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path,data):
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    temp.replace(path)


def normalized_text(value):
    value=re.sub(r'<br\s*/?>',' ',str(value or ''),flags=re.I)
    value=re.sub(r'<[^>]+>','',value)
    return ' '.join(html.unescape(value).split())


def validate_identity(record,video_id,data):
    info=data.get('informacio') or {}
    match=re.fullmatch(r'crid://crid\.3cat\.cat/id/asset/(\d+)-(\d+)-(\d+)',record['crid'])
    actual=[str(info.get(k)) for k in ['op','capitol','programa_id']]
    expected=list(match.groups()) if match else []
    return {'verified':bool(match) and str(info.get('id'))==video_id and actual==expected,
            'requested_video_id':video_id,'returned_video_id':info.get('id'),
            'crid_components':expected,'api_op_capitol_programa_id':actual,
            'method':'Exact media informacio.id == source ProgramURL pid, and informacio.op/capitol/programa_id == CRID components; no fuzzy matching'}


def media_values(data):
    info=data['informacio']
    languages=data.get('idiomes') or []
    audio=sorted({LANGUAGES[v['id']] for v in languages if v.get('id') in LANGUAGES})
    subtitles=data.get('subtitols') or []
    subtitle_codes=sorted({v['iso'].lower() for v in subtitles if re.fullmatch(r'[a-zA-Z]{2,3}(?:[-_][a-zA-Z0-9]+)*',v.get('iso',''))})
    media=data.get('media') or {}
    renditions=media if isinstance(media,list) else [media]
    geo_codes=sorted({v['geo'] for v in renditions if isinstance(v,dict) and isinstance(v.get('geo'),str)})
    # Official HbbTV geo helper accepts TOTS from every currentZone.
    # Other codes are interpreted only where that same helper documents them.
    geo_blocked=False if 'TOTS' in geo_codes else (True if geo_codes and set(geo_codes)<={'ESPANYA','CATALUNYA'} else None)
    advisory=info.get('codi_etic') or {}
    age=advisory if re.fullmatch(r'CE_(TP|\d+)',str(advisory.get('id',''))) else None
    return {'audio_languages':audio or None,'subtitle_languages':subtitle_codes or None,
            'geo_blocked':geo_blocked,'age_rating':age,
            'content_advisory_raw':advisory or None,
            'reported_languages_raw':languages,'subtitle_tracks_raw':subtitles,
            'geo_codes':geo_codes,'topic':info.get('tematica'),
            'media_title':info.get('titol'),'media_description':info.get('descripcio'),
            'media_broadcast_datetime':info.get('data_emissio'),
            'media_expiry_raw':info.get('data_caducitat'),
            'media_duration':info.get('durada'),'official_programme_url':info.get('permalink'),
            'unmapped_language_codes':sorted({v.get('id') for v in languages if v.get('id') and v['id'] not in LANGUAGES})}


def differences(record,values):
    result=[]
    for field,left,right in [('title',record.get('title'),values['media_title']),
                             ('description',record.get('description'),values['media_description'])]:
        if left!=right:
            a,b=normalized_text(left),normalized_text(right)
            relation='markup_or_whitespace_only' if a==b else ('dvbi_shortened' if b.startswith(a.rstrip('.… ')) else 'different_text')
            result.append({'field':field,'dvbi':left,'media_api':right,'relation':relation})
    # Broadcast date and availability start have different semantics; never
    # overwrite availability with publication/broadcast timestamps.
    obs=record['observations'][0]
    result.append({'field':'dates','dvbi_availability_start':obs['StartOfAvailability'],
                   'dvbi_availability_end':obs['EndOfAvailability'],
                   'media_broadcast_datetime':values['media_broadcast_datetime'],
                   'media_expiry_raw':values['media_expiry_raw'],
                   'relation':'Different concepts retained separately; no broadcast-to-rights mapping'})
    return result


def fetch(url,run,requests):
    global MEDIA_CONNECTION
    if requests:
        time.sleep(0.5)
    entry={'index':len(requests),'url':url,'started_at_utc':now()}
    requests.append(entry)
    try:
        parsed=urlsplit(url)
        if parsed.scheme!='https' or parsed.hostname!='dinamics.3cat.cat':
            raise RuntimeError('Unexpected media endpoint')
        if MEDIA_CONNECTION is None:
            MEDIA_CONNECTION=http.client.HTTPSConnection(parsed.hostname,timeout=30)
        MEDIA_CONNECTION.request('GET',parsed.path+'?'+parsed.query,headers={'Accept':'application/json','Accept-Encoding':'identity','User-Agent':'AAU-DVBI-Metadata-Research/1.0'})
        response=MEDIA_CONNECTION.getresponse()
        with response:
            entry.update(status=response.status,final_url=url,
                         headers={k:response.headers[k] for k in ['Content-Type','ETag','Last-Modified','Retry-After','Cache-Control'] if response.headers.get(k)})
            payload=response.read(2_000_001)
        file=run/'raw'/f'{entry["index"]+1:05d}.json'
        file.write_bytes(payload)
        entry.update(file=str(file.relative_to(run)),bytes=len(payload),sha256=hashlib.sha256(payload).hexdigest())
        if entry['status']==429 or entry['status']>=500:
            raise RuntimeError(f'HTTP {entry["status"]}; stopping globally without retry')
        if len(payload)>2_000_000:
            raise RuntimeError('Response exceeded 2 MB; saved body is truncated')
        if entry['status']!=200:
            return None,entry
        return json.loads(payload),entry
    except Exception as exc:
        entry['error']=str(exc)
        raise
    finally:
        entry['finished_at_utc']=now()
        save(run/'requests.json',requests)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--limit',type=int,help='Optional explicit sample limit; omitted traverses every eligible CRID')
    p.add_argument('--resume',type=Path,help='Reuse saved requests; never automatically retry a failed URL')
    args=p.parse_args()
    if os.getenv('P5_SOURCE_ACCESS_CONFIRMED') != 'true':
        raise RuntimeError('Operator must explicitly confirm source access before harvesting')
    source=BASE/'search/katalog_fuldt.json'
    rows=json.loads(source.read_text())
    input_status=json.loads((BASE/'search/katalog_fuldt_status.json').read_text())
    conflicts={r['crid'] for r in json.loads((BASE/input_status['run']/'field_conflicts.json').read_text())}
    run=args.resume.resolve() if args.resume else BASE/'enrichment/runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    (run/'raw').mkdir(parents=True,exist_ok=bool(args.resume))
    requests=json.loads((run/'requests.json').read_text()) if args.resume else []
    cache={r['url']:r for r in requests if r.get('file')}
    if any(r.get('status')==429 or r.get('status',0)>=500 or r.get('error') for r in requests):
        raise RuntimeError('Saved run stopped on an error; choose a fresh run after the external condition is resolved')
    if args.resume:
        previous_config=json.loads((run/'config.json').read_text())
        if previous_config['source_sha256']!=hashlib.sha256(source.read_bytes()).hexdigest():
            raise RuntimeError('Input catalogue changed; start a new run')
        for request in requests:
            if not request.get('file'):
                request['interrupted_without_response']=True
        history=json.loads((run/'config_history.json').read_text()) if (run/'config_history.json').exists() else []
        history.append(previous_config);save(run/'config_history.json',history)
        (run/'berig_3cat_metadata_resume.py').write_bytes(Path(__file__).read_bytes())
    save(run/'config.json',{'started_or_resumed_at_utc':now(),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
                          'operator_confirmed_source_access':True,
                          'pause_seconds':0.5,'profile':'apptv_hbbtv-html5_tv3','limit':args.limit,
                          'identity_contract_source':'enrichment/discovery-03/02.body and 03.body; discovery-01 AIT files; discovery-02 Player props',
                          'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    print('RUN',run,flush=True)
    attempted=0;stop_reason=None;comparisons=[];mapping=[]
    # Inspect gold cases first, then traverse all remaining eligible records.
    priority=set()  # Daily traversal is independent of historical evaluation cases.
    rows.sort(key=lambda r:(r['crid'] not in priority,r['crid']))
    try:
        for record in rows:
            record['field_sources']={'title':'dvbi','description':'dvbi','availability_window':'dvbi','categories':'dvbi'}
            if record['crid'] in conflicts:
                record['enrichment']={'status':'quarantined_source_crid_conflict'}
                continue
            if args.limit is not None and attempted>=args.limit:
                record['enrichment']={'status':'not_attempted_sample_limit'}
                continue
            urls={o['ProgramURL'] for o in record['observations']}
            if len(urls)!=1:
                record['enrichment']={'status':'ambiguous_source_url'}
                continue
            source_url=next(iter(urls)); parsed=urlsplit(source_url)
            ids=parse_qs(parsed.query).get('pid',[])
            if parsed.hostname!='dvbi-api.3cat.cat' or parsed.path!='/crid.3cat.cat/id/asset/ait.aitx' or len(ids)!=1 or not ids[0].isdigit():
                record['enrichment']={'status':'unsupported_source_link'}
                continue
            video_id=ids[0]
            url='https://dinamics.3cat.cat/pvideo/media.jsp?'+urlencode({'media':'video','idint':video_id,'profile':'apptv_hbbtv-html5_tv3'})
            attempted+=1
            if url in cache:
                req=cache[url]
                data=json.loads((run/req['file']).read_text()) if req.get('status')==200 else None
            else:
                data,req=fetch(url,run,requests);cache[url]=req
            identity=validate_identity(record,video_id,data or {})
            evidence={'source':'media-api','source_url':url,'retrieved_at_utc':req['finished_at_utc'],
                      'response_sha256':req.get('sha256'),'raw_file':str(run.relative_to(BASE)/req['file']) if req.get('file') else None,
                      'identity':identity,'source_program_url':source_url}
            mapping.append({'crid':record['crid'],**evidence})
            if not identity['verified']:
                record['enrichment']={'status':'identity_not_verified','evidence':evidence}
                continue
            values=media_values(data)
            for key in ['audio_languages','subtitle_languages','geo_blocked','age_rating']:
                record[key]=values[key]
                if values[key] is not None:
                    record['field_sources'][key]='media-api'
            record['enrichment']={'status':'verified','evidence':evidence,'metadata':values,
                                  'field_paths':{'audio_languages':'$.idiomes','subtitle_languages':'$.subtitols[*].iso',
                                                 'geo_blocked':'$.media.geo + official HbbTV geo helper',
                                                 'age_rating':'$.informacio.codi_etic','topic':'$.informacio.tematica',
                                                 'media_broadcast_datetime':'$.informacio.data_emissio',
                                                 'media_expiry_raw':'$.informacio.data_caducitat (only when present)'},
                                  'language_note':'Declared content-language tags, not a technical inspection of audio streams'}
            comparisons.append({'crid':record['crid'],'evidence':evidence,'comparisons':differences(record,values)})
            if attempted%25==0:
                print(json.dumps({'attempted':attempted,'requests':len(requests),'verified':sum(r.get('enrichment',{}).get('status')=='verified' for r in rows)},ensure_ascii=False),flush=True)
    except (Exception,KeyboardInterrupt) as exc:
        stop_reason=str(exc) or 'Interrupted'
    finally:
        if MEDIA_CONNECTION is not None:
            MEDIA_CONNECTION.close()
        for r in rows:
            if 'enrichment' not in r:
                r['enrichment']={'status':'not_attempted_stopped'}
        rows.sort(key=lambda r:r['crid'])
        counts=Counter(r['enrichment']['status'] for r in rows)
        summary={'finished_at_utc':now(),'source_records':len(rows),'attempted_records':attempted,'http_requests':len(requests),
                 'statuses':dict(counts),'stop_reason':stop_reason,'attempt_completed':stop_reason is None and args.limit is None,
                 'field_coverage':{k:sum(r.get(k) is not None for r in rows) for k in ['audio_languages','subtitle_languages','geo_blocked','age_rating']},
                 'api_expiry_field_present':sum(r['enrichment'].get('metadata',{}).get('media_expiry_raw') is not None for r in rows),
                 'playback_tested':False,'run':str(run.relative_to(BASE))}
        save(run/'identity_mapping.json',mapping);save(run/'comparisons.json',comparisons)
        save(run/'katalog_beriget.json',rows);save(run/'summary.json',summary)
        save(BASE/'search/katalog_beriget.json',rows);save(BASE/'search/katalog_beriget_status.json',summary)
        print(json.dumps(summary,ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
