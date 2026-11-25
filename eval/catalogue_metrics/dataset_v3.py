"""Generate the 200-question benchmark from the verified v2 evidence.

Run with python -m eval.catalogue_metrics.dataset_v3 after changing the templates.
"""
import csv, json, random
from copy import deepcopy
from pathlib import Path

SEED = 42

def main(output=None):
    base = Path(__file__).resolve().parents[1] / 'cases'
    with (base/'catalogue_bilingual_100_v2.csv').open(encoding='utf-8',newline='') as f:
     reader=csv.DictReader(f); fields=reader.fieldnames; old=list(reader)
    data=json.loads((base/'catalogue_bilingual_100_v2.json').read_text())
    targets=data['targets']; vod=[t for t in targets if t['kind']=='vod']; live=[t for t in targets if t['kind']=='live']
    rows=deepcopy(old)
    def add(**kw):
     row=dict.fromkeys(fields,'');row.update(kw);rows.append(row)
    direct=[
    ('Hej!','Hello!'),('Godmorgen!','Good morning!'),('Tak for hjælpen.','Thanks for your help.'),('Hvordan har du det?','How are you?'),
    ('Hvad kan du hjælpe mig med?','What can you help me with?'),('Hvordan stiller jeg et godt spørgsmål her?','How should I ask a good question here?'),
    ('Hvad betyder streaming?','What does streaming mean?'),('Hvad betyder undertekster?','What are subtitles?'),
    ('Hvad er forskellen på live-tv og on demand?','What is the difference between live TV and on-demand viewing?'),
    ('Hvad betyder en udsendelses varighed?','What does a programme’s duration mean?'),('Hvad er et tv-program?','What is a TV programme?'),
    ('Hvad betyder originalsprog?','What does original language mean?'),('Forklar kort, hvad en dokumentar er.','Briefly explain what a documentary is.'),
    ('Hvad er forskellen på en film og en serie?','What is the difference between a film and a series?'),
    ('Hvordan kan jeg gøre en søgning mere præcis?','How can I make a search more specific?')]
    for i,pair in enumerate(direct,1):
     for lang,question in zip(('da','en'),pair): add(id=f'catalogue-v3-direct-{i:02d}-{lang}',question=question,language=lang,response_language=lang,category='direct',expected_tool='llm_answer',notes='Direct request; judge usefulness and factual accuracy by hand.')
    rng = random.Random(SEED)
    selected = [t for source in ('ARD', '3CAT', 'ZDF')
                for t in rng.sample([v for v in vod if v['source'] == source], 5)]
    for i,t in enumerate(selected,1):
     title=t['record']['title']; source=t['source']
     reference = next(r for r in old if r['id'] == t['target_id'] + '-en')
     for lang in ('da','en'):
      q=(f'Find {title} på {source}.' if lang=='da' else f'Find {title} on {source}.')
      conv=f'v3-followup-{i:02d}-{lang}' if i<=5 else ''
      add(id=f'catalogue-v3-vod-{i:02d}-{lang}',question=q,language=lang,response_language=lang,category='title_lookup',conversation=conv,expected_tool='search_db',expected_filters=f'source={source}',expected_titles=reference['expected_titles'],notes=f"V2 target={t['target_id']}; reused evidence; catalogue snapshot must match.")
    for i,t in enumerate(live+[live[0]],1):
     # Reuse the verified requested time from the original paired case.
     original=next(r for r in old if r['id']==t['target_id']+'-en')
     filters=dict(part.strip().split('=',1) for part in original['expected_filters'].split(';'))
     stamp=filters['live']; date,time=stamp.split('T'); channel=filters['channel']; source=t['source']
     for lang in ('da','en'):
      q=(f'Hvilken udsendelse er på {channel} fra {source} den 25. november 2026 kl. {time}?' if lang=='da' else f'Which programme is on {source} channel {channel} on 25 November 2026 at {time}?')
      if i == 15:
       q += ' Angiv også start- og sluttid.' if lang == 'da' else ' Also give the start and end times.'
      add(id=f'catalogue-v3-live-{i:02d}-{lang}',question=q,language=lang,response_language=lang,category='live',expected_tool='search_db',expected_filters=f'source={source}; channel={channel}; live={stamp}',notes=f"V2 target={t['target_id']}; dated Europe/Berlin; requires matching historical guide snapshot; assess event identity, not title alone.")
    for i in range(1,6):
     for lang in ('da','en'):
      q='Hvorfor er det første resultat relevant for min søgning?' if lang=='da' else 'Why is the first result relevant to my search?'
      add(id=f'catalogue-v3-followup-{i:02d}-{lang}',question=q,language=lang,response_language=lang,category='result',conversation=f'v3-followup-{i:02d}-{lang}',expected_tool='llm_answer',notes='Judge explanation against the actual first result and saved search details; preceding search may return no result.')
    assert len(rows)==200 and len({r['id'] for r in rows})==200
    with Path(output or base/'catalogue_bilingual_200_v3.csv').open('w',encoding='utf-8',newline='') as f:
     w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)


if __name__ == "__main__":
    main()
