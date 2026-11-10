"""Fælles, offline regler for den lokale VOD-kontrakt."""
import datetime as DT
import hashlib
import json
from pathlib import Path
import os
import re
from urllib.parse import urlsplit

ROOT=Path(os.environ['P5_REFRESH_ROOT'])
HOME=ROOT/'normalized'
ISO3={'deu':'de','ger':'de','cat':'ca','spa':'es','eng':'en','fra':'fr','fre':'fr','ita':'it','dan':'da','nld':'nl','dut':'nl','pol':'pl','tur':'tr','ukr':'uk','ces':'cs','cze':'cs','slk':'sk','slo':'sk','nor':'no','ara':'ar'}
UNSPECIFIED={'ov','und','mul','zxx'}

def language_codes(values):
    return list(dict.fromkeys(ISO3.get(v.lower(),v) for v in (values or []) if isinstance(v,str) and v.lower() not in UNSPECIFIED and re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*',v)))

def utc(value):
    if value is None:return None
    try:
        d=DT.datetime.fromisoformat(value.replace('Z','+00:00'))
        if d.tzinfo is None:return None
        return d.astimezone(DT.timezone.utc).isoformat().replace('+00:00','Z')
    except (ValueError,TypeError,AttributeError,OverflowError):return None

def valid_url(value):
    if not isinstance(value,str) or any(c.isspace() for c in value):return False
    p=urlsplit(value)
    return p.scheme in ('http','https') and bool(p.netloc)

def unique(values):
    values=[v for v in values if v is not None]
    if not values:return None
    return values[0] if all(v==values[0] for v in values) else None

def duration(value):
    if not isinstance(value,str):return None
    m=re.fullmatch(r'P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?',value)
    if not m or not any(m.groups()):return None
    d,h,mi,s=m.groups();n=int(d or 0)*86400+int(h or 0)*3600+int(mi or 0)*60+float(s or 0)
    return int(n) if n.is_integer() else n

def age_min(value):
    if value=='CE_TP':return 0
    m=re.fullmatch(r'(?:FSK|CE_)(\d+)',value or '')
    return int(m[1]) if m and 0<=int(m[1])<=18 else None

def dump(path,value):
    path=Path(path);tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8');tmp.replace(path)

def export(stem,records,meta):
    dump(HOME/(stem+'.json'),{'meta':dict(meta,count=len(records)),'records':records})
    path=HOME/(stem+'.jsonl');tmp=path.with_suffix('.jsonl.tmp')
    with tmp.open('w',encoding='utf-8') as f:
        for r in records:
            line=json.dumps(r,ensure_ascii=False,allow_nan=False)
            for ch,escaped in [('\u2028',r'\u2028'),('\u2029',r'\u2029'),('\x85',r'\u0085')]:line=line.replace(ch,escaped)
            f.write(line+'\n')
    tmp.replace(path)

def country_access(record,country,region=None):
    # Svar om deklareret område, aldrig en afspilningsgaranti.
    geo=record['geo'];scope=geo['scope']
    if scope=='world':return 'allowed'
    if scope=='country':return 'allowed' if country.upper() in geo['countries'] else 'not_allowed'
    if scope=='region':
        matches=[r for r in geo['regions'] if r['country']==country.upper()]
        if not matches:return 'not_allowed'
        if region is None:return 'unknown'
        return 'allowed' if any(r['code']==region for r in matches) else 'not_allowed'
    return 'unknown'

class Evidence:
    def __init__(self):self.cache={};self.hashes={};self.expected=set()
    def read(self,file,sha256=None):
        path=ROOT/file
        if file not in self.cache:
            body=path.read_bytes();self.hashes[file]=hashlib.sha256(body).hexdigest()
            self.cache[file]=json.loads(body) if path.suffix in ('.json',) else body
        if sha256 and self.hashes[file]!=sha256:raise ValueError('Kildehash ændret: '+file)
        if sha256:self.expected.add(file)
        return self.cache[file]
