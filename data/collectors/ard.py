#!/usr/bin/env python3
"""Høst ARD Mediathekens 19 rubrikker, indholdslister og programdetaljer."""
import argparse
import datetime as dt
from email.utils import parsedate_to_datetime
import hashlib
import http.client
import json
from pathlib import Path
import os
import shutil
import sys
import time
import urllib.parse
import urllib.robotparser

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ARD_host import API, ROOT, USER_AGENT, item_links, normalize, write_json
from ard_quality import live_exclusion, quarantine_failure

SEED = API + '/page-gateway/pages/ard/compilation/alle-rubriken?embedded=true'
RETRIES = 3  # ekstra forsøg ved 429/5xx eller netværksfejl
MAX_RETRY_WAIT = 120.0  # længere serverpause afbryder kørslen; der prøves aldrig for tidligt
MAX_CONSECUTIVE_DETAIL_FAILURES = 10  # stop hvis ARD ser ud til at være nede


class HTTPError(RuntimeError):
    def __init__(self, status, message=None):
        super().__init__(message or f'HTTP {status}')
        self.status = status
        self.attempts = 1
        self.source_file = None


class TransientError(HTTPError):
    """429, 5xx eller netværksfejl: må prøves igen."""


def backoff(attempt, retry_after=None, *, now=None):
    wait = 5.0 * 2 ** attempt
    if retry_after:
        value = retry_after.strip()
        if value.isascii() and value.isdigit():
            wait = float(value)
        else:
            try:
                retry_at = parsedate_to_datetime(value)
                wait = max(0.0, (retry_at - (now or dt.datetime.now(dt.timezone.utc))).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass
    if wait > MAX_RETRY_WAIT:
        raise RuntimeError(f'Retry-After kræver {wait:.0f} s pause; kørslen stoppes uden tidligt genforsøg')
    return wait

def safe_url(url):
    p = urllib.parse.urlsplit(url)
    return p.scheme == 'https' and p.netloc == 'api.ardmediathek.de' and '{' not in url


def page_url(url, page, size):
    p = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(p.query))
    q.update(pageNumber=str(page), pageSize=str(size))
    return urllib.parse.urlunsplit(p._replace(query=urllib.parse.urlencode(q)))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path)
    p.add_argument('--resume', type=Path, help='Genbrug allerede gemte svar fra en kørsel')
    p.add_argument('--discover-only', action='store_true', help='Hent rubrikker/lister uden programdetaljer')
    p.add_argument('--delay', type=float, default=0.5)
    args = p.parse_args(argv)
    if args.delay < 0.5 or (args.resume and args.out):
        p.error('--delay skal være mindst 0,5; vælg enten --out eller --resume')
    now = dt.datetime.now(dt.timezone.utc)
    out = args.resume or args.out or ROOT / 'raw/ard'
    if args.resume:
        if not (out / 'config.json').exists():
            p.error('Resume kræver en eksisterende katalogkørsel')
    else:
        out.mkdir(parents=True, exist_ok=False)
        (out / 'raw').mkdir()
        write_json(out / 'config.json', {'seed':SEED, 'delay':args.delay, 'created_at':now.isoformat(),
            'scope':'19 rubrikker med direkte indholdslister og deres programdetaljer. Videre links til serier/undersider registreres, men gennemløbes ikke rekursivt.',
            'full_provider_coverage_confirmed':False})
    shutil.copyfile(__file__, out / ('hoest_ard_katalog_resume.py' if args.resume else 'hoest_ard_katalog.py'))
    log_path = out / 'requests.jsonl'
    logs = [json.loads(x) for x in log_path.read_text().splitlines()] if log_path.exists() else []
    cache = {r['url']:r for r in logs if r.get('status')==200 and not r.get('error')}
    unavailable = {r['url']:r for r in logs if r.get('error') and r.get('kind')=='programme' and r['url'] not in cache}
    if logs and (logs[-1].get('status')==429 or (logs[-1].get('status') or 0)>=500):
        p.error('Sidste svar var 429/5xx. Ingen automatisk genoptagelse efter serverafvisning.')
    connection = http.client.HTTPSConnection('api.ardmediathek.de', timeout=45)
    robots = urllib.robotparser.RobotFileParser()
    last_end = 0
    catalogue, widgets, categories, onward, failures = {}, [], [], {}, []
    excluded, quarantined = [], []
    status = {'phase':'discovery','completed':False,'stop_reason':None,'full_provider_coverage_confirmed':False}

    def save():
        status.update(unique_items=len(catalogue), verified_details=sum('metadata' in r for r in catalogue.values()),
                      category_count=len(categories), widget_count=len(widgets), onward_links=len(onward),
                      failures=len(failures), http_requests=len(logs), updated_at=dt.datetime.now(dt.timezone.utc).isoformat())
        status.update(excluded_live=len(excluded), quarantined_details=len(quarantined))
        write_json(out / 'progress.json', status)
        write_json(out / 'katalog.json', list(catalogue.values()))
        write_json(out / 'categories.json', categories)
        write_json(out / 'widgets.json', widgets)
        write_json(out / 'onward_links.json', list(onward.values()))
        write_json(out / 'unverified.json', failures)
        write_json(out / 'excluded_live.json', excluded)
        write_json(out / 'quarantine.json', quarantined)

    def fetch(url, kind, text=False):
        for attempt in range(RETRIES + 1):
            try:
                return fetch_once(url, kind, text)
            except HTTPError as error:
                error.attempts = attempt + 1
                if not isinstance(error, TransientError):
                    raise
                connection.close()
                if attempt == RETRIES:
                    raise
                wait = backoff(attempt, getattr(error, 'retry_after', None))
                print(f'{error} på {url}; nyt forsøg {attempt + 1}/{RETRIES} om {wait:.0f} s', flush=True)
                time.sleep(wait)

    def fetch_once(url, kind, text=False):
        nonlocal last_end
        if not safe_url(url):
            raise ValueError(f'Ikke tilladt API-adresse: {url}')
        if kind != 'robots' and not robots.can_fetch(USER_AGENT, url):
            raise ValueError(f'robots.txt afviser {url}')
        if url in cache:
            r = cache[url]; body = (out / r['file']).read_bytes()
            if hashlib.sha256(body).hexdigest()!=r['sha256']:
                raise ValueError('Cache-hash matcher ikke')
            return (body.decode() if text else json.loads(body)), r['file']
        time.sleep(max(0, args.delay - (time.monotonic()-last_end)))
        name=f'raw/{len(logs)+1:06d}.json' if not text else f'raw/{len(logs)+1:06d}.txt'
        r={'url':url,'kind':kind,'file':name,'status':None,'fetched_at':dt.datetime.now(dt.timezone.utc).isoformat()}
        try:
            parts=urllib.parse.urlsplit(url)
            try:
                connection.request('GET',urllib.parse.urlunsplit(('', '',parts.path,parts.query,'')),headers={'User-Agent':USER_AGENT,'Accept':'application/json' if not text else 'text/plain'})
                response=connection.getresponse()
                r['status']=response.status
                r['headers']={key:response.getheader(key) for key in
                              ('ETag','Last-Modified','Retry-After','Content-Type') if response.getheader(key)}
                body=response.read()
            except (http.client.HTTPException, OSError) as error:
                failure=TransientError(r['status'], type(error).__name__)
                failure.retry_after=r.get('headers',{}).get('Retry-After')
                raise failure from error
            (out/name).write_bytes(body)
            r.update(bytes=len(body),sha256=hashlib.sha256(body).hexdigest())
            if response.status == 429 or response.status >= 500:
                error=TransientError(response.status); error.retry_after=response.getheader('Retry-After'); raise error
            if response.status != 200:
                raise HTTPError(response.status)
            result=body.decode('utf-8') if text else json.loads(body)
            if not text and not isinstance(result,dict):
                raise ValueError('API-svaret er ikke et JSON-objekt')
            return result,name
        except BaseException as error:
            r['error']=str(error) or type(error).__name__
            if isinstance(error,HTTPError) and (out/name).exists():
                error.source_file=name
            raise
        finally:
            last_end=time.monotonic()
            logs.append(r)
            with log_path.open('a',encoding='utf-8') as f:f.write(json.dumps(r,ensure_ascii=False)+'\n')

    def collect(data, category, widget, raw_file):
        # Kun teasere, aldrig den indlejrede "show"-beskrivelse som programtekst.
        for teaser in data.get('teasers',[]):
            links=item_links({'teasers':[teaser]})
            if links:
                item=links[0]; source_id=item['source_id']
                row=catalogue.setdefault(source_id,dict(item, observations=[]))
                row['observations'].append({'category':category,'widget':widget,'source_file':raw_file,'teaser':teaser})
            else:
                target=(teaser.get('links') or {}).get('target') or {}
                url=target.get('href')
                if url:
                    record=onward.setdefault(url,{'url':url,'title':target.get('title'),'type':teaser.get('type'),'observed_in':[]})
                    ref={'category':category,'widget':widget,'source_file':raw_file}
                    if ref not in record['observed_in']:record['observed_in'].append(ref)

    try:
        robot_text,_=fetch(API+'/robots.txt','robots',text=True)
        robots.parse(robot_text.splitlines())
        index,index_file=fetch(SEED,'category_index')
        for widget in index.get('widgets',[]):
            for t in widget.get('teasers',[]):
                target=(t.get('links') or {}).get('target') or {}
                url=target.get('href','')
                if safe_url(url) and '/pages/ard/editorial/' in url:
                    if not any(c['url']==url for c in categories):categories.append({'title':t.get('longTitle'),'url':url,'source_file':index_file})
        if not categories:raise ValueError('Ingen rubrikker fundet')
        for ci,category in enumerate(categories,1):
            page,page_file=fetch(category['url'],'category')
            for w in page.get('widgets',[]):
                record={'category':category['title'],'id':w.get('id'),'title':w.get('title'),'source_file':page_file,
                        'pagination':w.get('pagination'),'observed_teasers':len(w.get('teasers',[])),'pages':[page_file],'issues':[]}
                collect(w,category['title'],w.get('title'),page_file)
                pagination=w.get('pagination') or {}
                number=pagination.get('pageNumber',0); size=pagination.get('pageSize'); total=pagination.get('totalElements')
                url=((w.get('links') or {}).get('self') or {}).get('href','')
                if isinstance(size,int) and size>0 and isinstance(total,int):
                    if len(w.get('teasers',[]))<min(size,max(0,total-number*size)):
                        record['issues'].append('Færre indlejrede teasere end pagination angiver; mulig udbyderfiltrering')
                    seen={tuple(t.get('id') for t in w.get('teasers',[]))}
                    while (number+1)*size<total:
                        if not safe_url(url):
                            record['issues'].append('Manglende gyldigt pagineringslink');break
                        number+=1
                        extra,extra_file=fetch(page_url(url,number,size),'widget_page')
                        ep=extra.get('pagination') or {}
                        if ep.get('pageNumber')!=number or ep.get('pageSize')!=size:
                            raise ValueError('Udbyderen fulgte ikke widget-pagineringen')
                        signature=tuple(t.get('id') for t in extra.get('teasers',[]))
                        if signature in seen:
                            record['issues'].append('Gentaget side; paginering stoppet');break
                        seen.add(signature)
                        record['pages'].append(extra_file)
                        record['observed_teasers']+=len(extra.get('teasers',[]))
                        collect(extra,category['title'],w.get('title'),extra_file)
                elif w.get('teasers'):
                    record['issues'].append('Ingen brugbar pagination; dækning ukendt')
                widgets.append(record)
            save()
            print(f'Rubrik {ci}/{len(categories)}: {category["title"]}; {len(catalogue)} unikke programlinks',flush=True)
        status['discovery_completed']=True
        status['phase']='details' if not args.discover_only else 'discovery_only'
        save()
        if not args.discover_only:
            consecutive=0
            for i,row in enumerate(catalogue.values(),1):
                if row['url'] in unavailable:
                    failure=unavailable[row['url']]
                    if failure.get('status') in (401,403):
                        raise HTTPError(failure['status'])
                    attempts=sum(r.get('kind')=='programme' and r['url']==row['url'] and r.get('status')==failure.get('status') for r in logs)
                    quarantine=quarantine_failure(row['source_id'],failure.get('status'),attempts,failure.get('file'),row['url'])
                    if quarantine:
                        row['detail_status']='quarantined';quarantined.append(quarantine);continue
                    row['detail_status']='unavailable' if failure.get('status') in (404,410) else 'failed'
                    failures.append({'source_id':row['source_id'],'source_file':failure['file'] if (out/failure['file']).exists() else None,
                                     'reason':failure['error'],'request_url':row['url'],'not_retried':True})
                    continue
                try:
                    detail,raw_file=fetch(row['url'],'programme')
                    consecutive=0
                except HTTPError as error:
                    # Adgangsfejl og uventede HTTP-statusser stopper hele kørslen.
                    if not isinstance(error,TransientError) and error.status not in (404,410):
                        raise
                    quarantine=quarantine_failure(row['source_id'],error.status,error.attempts,error.source_file,row['url'])
                    if quarantine:
                        row['detail_status']='quarantined';quarantined.append(quarantine);continue
                    consecutive+=1
                    row['detail_status']='failed' if isinstance(error,TransientError) else 'unavailable'
                    failures.append({'source_id':row['source_id'],'source_file':error.source_file,'reason':str(error),
                                     'request_url':row['url'],'retries':error.attempts-1})
                    if consecutive>=MAX_CONSECUTIVE_DETAIL_FAILURES:
                        raise RuntimeError(f'{consecutive} programdetaljer i træk fejlede; ARD ser ud til at være nede') from error
                    continue
                live=live_exclusion(detail,row['source_id'],raw_file)
                if live:
                    row['detail_status']='excluded_live';excluded.append(live);continue
                try:
                    row['metadata']=normalize(detail,row,raw_file)
                    row['detail_status']='verified'
                except (ValueError,TypeError,KeyError,AttributeError) as error:
                    row['detail_status']='unverified'
                    failures.append({'source_id':row['source_id'],'source_file':raw_file,'reason':str(error)})
                if i%25==0 or i==len(catalogue):
                    save();print(f'Detaljer {i}/{len(catalogue)}; {status["verified_details"]} verificeret',flush=True)
            status.update(completed=True,phase='completed')
    except (Exception,KeyboardInterrupt) as error:
        status.update(stop_reason=str(error) or type(error).__name__,phase='stopped')
        print(f'Stoppet: {status["stop_reason"]}',file=sys.stderr)
    finally:
        save();connection.close();print(f'Gemt i: {out}',flush=True)
    return 0 if status.get('discovery_completed') and not status['stop_reason'] else 1

if __name__=='__main__':sys.exit(main())
