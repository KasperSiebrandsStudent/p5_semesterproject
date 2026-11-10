#!/usr/bin/env python3
"""Normaliser kun VOD. Aktive anbefalinger, fuld diagnostik og karantæne eksporteres adskilt."""
import argparse
import collections as C
import datetime as DT
import json
from catalogue_utils import HOME,language_codes,utc,age_min,export

p=argparse.ArgumentParser(description=__doc__);p.add_argument('--as-of',help='Fast vurderingstidspunkt med tidszone (til reproducerbarhed)');a=p.parse_args()
reference=utc(a.as_of) if a.as_of else utc(DT.datetime.now(DT.timezone.utc).isoformat())
if not reference:p.error('Vurderingstidspunkt skal have eksplicit tidszone')
now=DT.datetime.fromisoformat(reference.replace('Z','+00:00'))
source=json.loads((HOME/'katalog_v0.json').read_text());rows=source['records'];bad=[]
for r in rows:
    if r['content_scope']!='vod' or (r['source_psm']=='ard' and r['source_system']!='mediathek'):raise ValueError('Lineært indhold i VOD-adapter')
    r['raw']['audio_language_codes']=r['audio_languages'][:];r['raw']['subtitle_language_codes']=r['subtitle_languages'][:]
    r['audio_languages']=language_codes(r['audio_languages']);r['subtitle_languages']=language_codes(r['subtitle_languages'])
    r['language']=r['audio_languages'][0] if len(r['audio_languages'])==1 else None
    r['language_source']=('api' if r['source_psm']=='3cat' else 'source') if r['language'] else None
    # Legacy-felt: tekstgæt sammenlignes aldrig med lydsprog.
    r['language_conflict']=None
    r['genre']=[];r['genre_mapping_status']='not_inferred'
    r['retrieved_at']=utc(r['retrieved_at'])
    for ev in r['provenance']:ev['retrieved_at']=utc(ev['retrieved_at'])
    for w in r['availability_windows']:
        for k in ['start','end']:
            before=w[k];w[k]=utc(before)
            if before and not w[k]:bad.append({'id':r['id'],'field':'availability_windows.'+k,'raw':before})
    starts=set(w['start'] for w in r['availability_windows'] if w['start']);ends=set(w['end'] for w in r['availability_windows'] if w['end'])
    r['availability_conflict']=len(starts)>1 or len(ends)>1
    r['available_from']=next(iter(starts)) if len(starts)==1 else None
    r['available_to']=next(iter(ends)) if len(ends)==1 else None
    r['availability_end_source']=' + '.join(dict.fromkeys(w['source'] for w in r['availability_windows'] if w['end'])) if len(ends)==1 else 'conflict' if len(ends)>1 else None
    r['available_to_open_ended']=None
    r['far_future_end_marker']=bool(r['available_to'] and int(r['available_to'][:4])>=2090)
    r['availability_evaluated_at']=reference
    start=DT.datetime.fromisoformat(r['available_from'].replace('Z','+00:00')) if r['available_from'] else None
    end=DT.datetime.fromisoformat(r['available_to'].replace('Z','+00:00')) if r['available_to'] else None
    if start and end and start>end:
        r['availability_conflict']=True;r['raw']['invalid_window_order']=True
    r['availability_status']='unknown'
    if not r['availability_conflict']:
        if (end and end<=now) or (start and start>now):r['availability_status']='not_available'
        elif start and end and start<=now<end:r['availability_status']='available'
    gr=r['geo']['raw'] or {};g=r['geo']
    if r['source_psm']=='3cat':
        codes=gr.get('geo_codes') or []
        if codes==['TOTS']:g.update(restricted=False,countries='world',scope='world')
        elif codes==['ESPANYA']:g.update(restricted=True,countries=['ES'],scope='country')
        elif codes==['CATALUNYA']:g.update(restricted=True,countries='unknown',scope='region',regions=[{'code':'CATALUNYA','scheme':'3cat-geo','country':'ES'}],region_note='Regional kildekode; ES alene dokumenterer ikke adgang i hele Spanien')
    else:
        x,y=gr.get('teaser_geoblocked'),gr.get('media_geoblocked')
        g['conflict']=isinstance(x,bool) and isinstance(y,bool) and x!=y
        # Begge kildeflag bevares; hverken false eller true beviser et landeområde.
        g.update(restricted=None,countries='unknown',scope='unknown')
    r['age_min']=age_min(r['age_rating'])
    reasons=[]
    if r['quality_status']=='quarantined':reasons.append('source_crid_conflict')
    if not r['title']:reasons.append('missing_title')
    if r['asset_type'] in ['EXTRA_TRAILER','EXTRA_BONUS_CONTENT','EXTRA_MAKING_OF']:reasons.append('supplementary_asset')
    if r['availability_status']=='not_available':reasons.append('outside_reported_window')
    r['recommendation_exclusion_reasons']=reasons;r['recommendation_eligible']=not reasons
all_vod=rows;active=[r for r in rows if r['recommendation_eligible']];quarantine=[r for r in rows if r['quality_status']=='quarantined'];other=[r for r in rows if not r['recommendation_eligible'] and r['quality_status']!='quarantined']
meta={'version':'vod-normaliseret-v1.1','built_at':DT.datetime.now(DT.timezone.utc).isoformat(),'availability_reference_time':reference,'schema':'interface/light_index_schema_v1.json','scope':'vod_only','source_count':len(rows),'active_count':len(active),'quarantine_count':len(quarantine),'other_excluded_count':len(other),
    'default_policy':'Source-safe VOD with title; unknown access/availability retained; known outside-window and trailers/bonus/making-of excluded from default recommendations, preserved in diagnostic exports.',
    'genre_policy':'No precise genre inferred from rubrik/brand/format; categories remain available.','invalid_values':bad}
for stem,data,purpose in [('katalog_vod_alle',all_vod,'complete_vod_diagnostics'),('katalog_normaliseret',active,'default_recommendation_index'),('katalog_karantaene',quarantine,'source_identity_conflicts'),('katalog_supplerende',other,'nondefault_vod_content')]:export(stem,data,dict(meta,purpose=purpose))
print(json.dumps({k:v for k,v in meta.items() if k in ['source_count','active_count','quarantine_count','other_excluded_count','invalid_values']},ensure_ascii=False))
