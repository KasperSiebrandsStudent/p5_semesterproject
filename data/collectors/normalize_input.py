#!/usr/bin/env python3
"""Adapter fra gemte kilder til VOD-only v0. Ingen netværk; rå kilder ændres ikke."""
import collections as C
import datetime as DT
import hashlib
import json
from pathlib import Path
import os
from urllib.parse import parse_qs,urlsplit
from catalogue_utils import HOME,ROOT,Evidence,duration,unique,valid_url,export,dump

BASE3='raw/3cat/'
BASEA='raw/ard/'
P3=BASE3+'search/katalog_beriget.json';PA=BASEA+'programmer.json'
E=Evidence();findings=[]
LIC3=LICA='Metadata collection requested by project operator; provider terms not independently verified by this program'

def proof(file,url,at,sha,role):
    E.read(file,sha)
    return dict(file=file,url=url,retrieved_at=at,sha256=sha,role=role)

def link(url,kind,ref,content_type=None):
    return dict(url=url,kind=kind,source_ref=ref,content_type=content_type) if valid_url(url) else None

def record(psm,system,sid):
    return dict(id=f'{psm}:{system}:{sid}',source_psm=psm,source_system=system,source_id=sid,content_scope='vod',
        title=None,description=None,language=None,language_source=None,language_conflict=None,
        audio_languages=[],subtitle_languages=[],metadata_language=None,metadata_language_declared=[],
        genre=[],categories=[],genre_mapping_status='not_inferred',duration_s=None,duration_source=None,duration_conflict=False,
        asset_type=None,quality_status='source_only',enrichment_status=None,recommendation_eligible=False,recommendation_exclusion_reasons=['not_evaluated'],
        available_from=None,available_to=None,available_to_open_ended=None,far_future_end_marker=False,
        availability_status='unknown',availability_evaluated_at=None,availability_conflict=False,availability_windows=[],availability_end_source=None,
        geo=dict(raw=None,restricted=None,countries='unknown',regions=[],scope='unknown',conflict=False,region_note=None),
        age_rating=None,age_min=None,subtitles=None,audio_description=None,sign_language=None,
        programme_url=None,playback_url=None,playback_url_kind=None,hbbtv_ait_urls=[],stream_urls=[],links=[],playback_tested=False,
        source_url=None,retrieved_at=None,license_basis=LIC3 if psm=='3cat' else LICA,provenance=[],raw={})

out=[]
for b in E.read(P3):
    status=b['enrichment']['status'];verified=status=='verified';obs=b['observations'];ev=b['enrichment'].get('evidence') or {}
    r=record('3cat','dvbi+api' if verified else 'dvbi',b['crid']);r.update(title=b.get('title'),description=b.get('description'),enrichment_status=status,
        quality_status='quarantined' if status=='quarantined_source_crid_conflict' else 'verified' if verified else 'source_only',
        categories=[c['title'] for c in b.get('categories',[])],metadata_language_declared=list(dict.fromkeys(o['declared_metadata_language'] for o in obs if o.get('declared_metadata_language'))))
    r['raw']={'source_record_file':P3,'title_variants':b.get('title_variants',[]),'description_variants':b.get('description_variants',[]),
        'enrichment':b['enrichment'],'source_observations':[{k:o.get(k) for k in ['title','description','PublishedDuration','StartOfAvailability','EndOfAvailability','ProgramURL','raw_file','serviceIDRef','declared_metadata_language']} for o in obs],
        'metadata_language_note':'DVB-I declares en on these records; text language is unverified/suspect, never used as audio language.'}
    for o in obs:
        f=BASE3+b['harvest_run']+'/'+o['raw_file'];r['provenance'].append(proof(f,o['source_url'],o['retrieved_at_utc'],o['response_sha256'],'dvbi_vod'))
        r['availability_windows'].append(dict(source='dvbi',start=o.get('StartOfAvailability'),end=o.get('EndOfAvailability')))
        u=o.get('ProgramURL')
        if u:
            kind='hbbtv_ait' if o.get('program_url_content_type')=='application/vnd.dvb.ait+xml' else 'unclassified'
            l=link(u,kind,f,o.get('program_url_content_type'))
            if l and l not in r['links']:r['links'].append(l)
    r['source_url']=obs[0]['source_url'];r['retrieved_at']=obs[0]['retrieved_at_utc']
    durations=[duration(o.get('PublishedDuration')) for o in obs];r['duration_s']=unique(durations);r['duration_conflict']=len(set(v for v in durations if v is not None))>1;r['duration_source']='dvbi_consensus' if r['duration_s'] is not None else None
    if ev.get('raw_file'):
        af=BASE3+ev['raw_file'];api=E.read(af,ev['response_sha256']);r['provenance'].append(proof(af,ev['source_url'],ev['retrieved_at_utc'],ev['response_sha256'],'verified_media_api' if verified else 'unverified_api_join'))
        if verified:
            info=api.get('informacio') or {};pid=parse_qs(urlsplit(ev['source_program_url']).query)['pid'][0]
            parts=b['crid'].rsplit('/',1)[-1].split('-')
            if str(info.get('id'))!=pid or parts!=[str(info.get(k)) for k in ['op','capitol','programa_id']]:raise ValueError('Verificeret 3Cat-kobling stemmer ikke '+b['crid'])
            m=b['enrichment']['metadata'];r['audio_languages']=list(m.get('audio_languages') or [])
            tracks=api.get('subtitols');r['subtitles']=bool(tracks) if isinstance(tracks,list) else None
            r['subtitle_languages']=list(dict.fromkeys(t['iso'] for t in (tracks or []) if t.get('iso')))
            r['age_rating']=(info.get('codi_etic') or {}).get('id')
            r['geo']['raw']={'geo_blocked':b.get('geo_blocked'),'geo_codes':m.get('geo_codes')}
            r['raw'].update(subtitle_tracks=tracks,audio_languages=list(m.get('audio_languages') or []),reported_languages_raw=api.get('idiomes'),media_title=info.get('titol'),media_description=info.get('descripcio'),content_advisory_raw=info.get('codi_etic'),media_expiry_raw=info.get('data_caducitat'),media_broadcast_raw=info.get('data_emissio'))
            expiry=(info.get('data_caducitat') or {}).get('utc')
            if expiry:r['availability_windows'].append(dict(source='media-api',start=None,end=expiry))
            r['programme_url']=info.get('permalink') if valid_url(info.get('permalink')) else None
            if r['programme_url']:r['links'].append(link(r['programme_url'],'programme_page',af))
            stream_values=(api.get('media') or {}).get('url') or []
            if isinstance(stream_values,str):stream_values=[{'file':stream_values}]
            elif isinstance(stream_values,dict):stream_values=[stream_values]
            for v in stream_values:
                if isinstance(v,dict):
                    l=link(v.get('file'),'stream',af)
                    if l:l.update(active=v.get('active'),label=v.get('label'));r['links'].append(l)
    out.append(r)
    if ev.get('raw_file'):E.cache.pop(BASE3+ev['raw_file'],None)

requests={j['file']:j for j in (json.loads(l) for l in (ROOT/(BASEA+'requests.jsonl')).read_text().splitlines())}
catalogue={r['source_id']:r for r in E.read(BASEA+'katalog.json')}
for m in E.read(PA):
    r=record('ard','mediathek',m['id']);rf=BASEA+m['source_file'];req=requests[m['source_file']];d=E.read(rf,req['sha256'])
    w=next(w for w in d['widgets'] if w.get('type')=='player_ondemand')
    if urlsplit(req['url']).path.rsplit('/',1)[-1]!=m['id']:raise ValueError('ARD request-ID mismatch')
    if w.get('id')!=m['id']:raise ValueError('ARD player-ID mismatch')
    for field,key in [('title','title'),('description','synopsis')]:
        if m.get(field)!=w.get(key):findings.append({'id':r['id'],'field':field,'source':'player','issue':'Corrected upstream derived value from raw'})
    media=(w.get('mediaCollection') or {}).get('embedded') or {};meta=media.get('meta') or {};streams=media.get('streams') or []
    r.update(title=w.get('title'),description=w.get('synopsis'),asset_type=d.get('coreAssetType'),quality_status='verified',enrichment_status='verified_source_identity',categories=m.get('categories') or [],
        source_url=req['url'],retrieved_at=req['fetched_at'])
    r['provenance']=[proof(rf,req['url'],req['fetched_at'],req['sha256'],'ard_vod_player')]
    observations=catalogue[m['id']]['observations']
    r['categories']=list(dict.fromkeys(o['category'] for o in observations))
    for f in dict.fromkeys(o['source_file'] for o in observations):
        info=requests[f];r['provenance'].append(proof(BASEA+f,info['url'],info['fetched_at'],info['sha256'],'ard_vod_catalogue'))
    teaser_durations=sorted({o['teaser']['duration'] for o in observations if isinstance(o['teaser'].get('duration'),(int,float)) and not isinstance(o['teaser'].get('duration'),bool)})
    audios=[]
    for stream in streams:
        for v in stream.get('media') or []:
            for audio in v.get('audios') or []:
                if audio not in audios:audios.append(audio)
            l=link(v.get('url'),'stream',rf,v.get('mimeType'))
            if l:
                l.update(audio_tracks=v.get('audios') or [],hbbtv_variant=v.get('isHbbtv'));r['links'].append(l)
    r['audio_languages']=list(dict.fromkeys(a['languageCode'] for a in audios if a.get('languageCode')))
    subs=media.get('subtitles');bf=w.get('binaryFeatures') or []
    embedded_subs=[t for s in streams for v in (s.get('media') or []) for t in (v.get('subtitles') or [])]
    has_embedded=any(v.get('hasEmbeddedSubtitles') is True for s in streams for v in (s.get('media') or []))
    r['subtitle_languages']=list(dict.fromkeys(t['languageCode'] for t in (subs or [])+embedded_subs if t.get('languageCode')))
    r['subtitles']=True if subs or embedded_subs or has_embedded or 'UT' in bf else False if isinstance(subs,list) else None
    r['audio_description']=True if 'AD' in bf or any(a.get('kind')=='audio-description' for a in audios) else None
    r['sign_language']=True if 'DGS' in bf or any(s.get('videoLanguageCode') in ['dgs','gsg'] for s in streams) else None
    r['duration_s']=meta.get('durationSeconds');r['duration_source']='media-meta' if r['duration_s'] is not None else None
    if r['duration_s'] is None and len(teaser_durations)==1:
        r['duration_s']=teaser_durations[0];r['duration_source']='catalogue-teaser'
    r['duration_conflict']=bool(r['duration_s'] is not None and any(v!=r['duration_s'] for v in teaser_durations))
    r['age_rating']=w.get('maturityContentRating');r['geo']['raw']={'teaser_geoblocked':w.get('geoblocked'),'media_geoblocked':media.get('isGeoBlocked')}
    r['availability_windows']=[dict(source='widget',start=None,end=w.get('availableTo')),dict(source='media',start=None,end=meta.get('availableToDateTime'))]
    r['raw']={'source_record_file':PA,'decoded_source_id':m.get('decoded_source_id'),'publication_service':(w.get('publicationService') or {}).get('name'),'series':(w.get('show') or {}).get('title'),
        'core_asset_type':d.get('coreAssetType'),'audio_tracks':audios,'audio_languages':r['audio_languages'][:],'subtitle_tracks':subs,'binary_features':w.get('binaryFeatures'),
        'stream_language_codes':[s.get('videoLanguageCode') for s in streams if s.get('videoLanguageCode')],'media_age_rating':meta.get('maturityContentRating'),'media_title':meta.get('title'),'media_description':meta.get('synopsis'),
        'broadcasted_on':w.get('broadcastedOn'),'media_broadcasted_on':meta.get('broadcastedOnDateTime'),'source_duration_s':m.get('duration_seconds'),'teaser_duration_values':teaser_durations,'media_duration_s':meta.get('durationSeconds')}
    # Only explicit, identified web links: no URL assembled from an ID.
    for container in [d.get('links') or {},w.get('links') or {}]:
        for value in container.values():
            u=value.get('href') if isinstance(value,dict) else None
            if valid_url(u) and urlsplit(u).hostname in ['www.ardmediathek.de','ardmediathek.de']:
                r['links'].append(link(u,'programme_page',rf));r['programme_url']=r['programme_url'] or u
    out.append(r)
    E.cache.pop(rf,None)

for r in out:
    r['hbbtv_ait_urls']=list(dict.fromkeys(l['url'] for l in r['links'] if l['kind']=='hbbtv_ait'))
    r['stream_urls']=list(dict.fromkeys(l['url'] for l in r['links'] if l['kind']=='stream'))
    r['playback_url']=r['programme_url'];r['playback_url_kind']='programme_page' if r['programme_url'] else None
meta={'version':'vod-adapter-v0.1','built_at':DT.datetime.now(DT.timezone.utc).isoformat(),'schema':'interface/light_index_schema.json','scope':'vod_only','inputs':{f:E.hashes[f] for f in [P3,PA,BASEA+'katalog.json']},'availability_note':'Not evaluated until normaliser.py','linear_context':'katalog_lineaer_historik.jsonl (unchanged historic records)'}
export('katalog_v0',out,meta)
dump(HOME/'source_validation.json',{'verified_hashes':len(E.expected),'observed_files':len(E.hashes),'hashes':E.hashes,'mapping_findings':findings,'no_network':True})
print('VOD adapter:',len(out),'records;',len(E.expected),'evidence hashes checked')
