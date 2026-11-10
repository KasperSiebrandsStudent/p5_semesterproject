#!/usr/bin/env python3
"""Sequential traversal of source-advertised DVB-I categories and content groups.

Stops on 429/5xx, network errors, unexpected XML, or safety limits; never guesses
IDs or pagination parameters. Partial results remain exportable and are labelled.
"""
import argparse
from collections import Counter, deque
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import os
import shutil
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ROOT = Path(os.environ['P5_REFRESH_ROOT'])
BASE = ROOT / 'raw/3cat'
ENDPOINT = 'https://dvbi-api.3cat.cat/group_info'


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def text(node, name):
    return node.findtext('{*}' + name) if node is not None else None


def title(node):
    if node is None:
        return None
    titles = node.findall('.//{*}Title')
    main = next((t for t in titles if t.get('type') == 'main'), titles[0] if titles else None)
    return main.text if main is not None else None


def synopsis(node):
    if node is None:
        return None
    items = node.findall('.//{*}Synopsis')
    for length in ['long', 'medium', 'short']:
        value = next((t.text for t in items if t.get('length') == length and t.text), None)
        if value:
            return value
    return next((t.text for t in items if t.text), None)


class StopHarvest(Exception):
    pass


class Harvest:
    def __init__(self, run, pause=0.5, max_requests=2000, existing=False):
        self.run, self.pause, self.max_requests = run.resolve(), pause, max_requests
        (run / 'raw').mkdir(parents=True, exist_ok=existing)
        self.requests, self.records, self.groups, self.categories = [], {}, {}, {}
        self.queue, self.queued, self.completed = deque(), set(), set()
        self.edges, self.page_notes, self.errors = [], [], []
        self.occurrences, self.stop_reason = 0, None

    def schedule(self, kind, url, group_id=None, category=None):
        if url in self.queued:
            return
        self.queued.add(url)
        self.queue.append({'kind': kind, 'url': url, 'group_id': group_id, 'category': category})

    def fetch(self, job):
        url = job['url']
        if urlsplit(url).scheme != 'https' or urlsplit(url).hostname != 'dvbi-api.3cat.cat':
            raise StopHarvest('Unapproved pagination URL: ' + url)
        if len(self.requests) >= self.max_requests:
            raise StopHarvest('Configured request limit reached')
        if self.requests:
            time.sleep(self.pause)
        record = {'index': len(self.requests), **job, 'started_at_utc': now()}
        self.requests.append(record)
        started = time.monotonic()
        try:
            req = Request(url, headers={'Accept': 'application/xml', 'User-Agent': 'AAU-DVBI-Research-Harvest/1.0'})
            try:
                response = urlopen(req, timeout=30)
            except HTTPError as exc:
                response = exc
            with response:
                record.update(status=response.code, final_url=response.geturl(),
                              headers={k: response.headers[k] for k in ['Content-Type','ETag','Last-Modified','Retry-After','Cache-Control'] if response.headers.get(k)})
                payload = response.read(16_000_001)
            file = self.run / 'raw' / f'{record["index"]+1:05d}.body'
            file.write_bytes(payload)
            record.update(file=str(file.relative_to(self.run)), bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
            if record['status'] == 429 or record['status'] >= 500:
                raise StopHarvest(f'HTTP {record["status"]}: no retry; entire harvest stopped')
            if record['status'] != 200:
                raise StopHarvest(f'Unexpected HTTP {record["status"]}; no silent skipping')
            if len(payload) > 16_000_000:
                raise StopHarvest('Response exceeded 16 MB; saved body truncated')
            root = ET.fromstring(payload)
            record['xml_root'] = root.tag
            record['xml_counts'] = dict(Counter(e.tag.split('}')[-1] for e in root.iter()))
            if root.tag.split('}')[-1] != 'TVAMain':
                raise StopHarvest('Unexpected XML root: ' + root.tag)
            return root, record
        except Exception as exc:
            record['error'] = str(exc)
            raise StopHarvest(str(exc)) from exc
        finally:
            record['finished_at_utc'] = now()
            record['elapsed_seconds'] = round(time.monotonic() - started, 3)
            save(self.run / 'requests.json', self.requests)

    def consume(self, root, request, job):
        groups = root.findall('.//{*}GroupInformation')
        for g in groups:
            gid = g.get('groupId')
            if not gid:
                continue
            entry = self.groups.setdefault(gid, {'id': gid, 'title': title(g), 'source_requests': []})
            entry['source_requests'].append(request['index'])
            entry['reported_numOfItems'] = g.get('numOfItems')
            for member in g.findall('{*}MemberOf'):
                if member.get('crid'):
                    edge = (member.get('crid'), gid)
                    if edge not in self.edges:
                        self.edges.append(edge)
        if job['kind'] == 'categories':
            for g in groups:
                if g.find('{*}MemberOf') is None:
                    continue
                gid = g.get('groupId')
                self.categories[gid] = {'id': gid, 'title': title(g)}
                self.schedule('groups', ENDPOINT + '?' + urlencode({'groupId': gid, 'sid': 'cgsid_tv3'}), gid, gid)
        else:
            for g in groups:
                gid = g.get('groupId')
                if not gid or gid == job['group_id'] or gid in self.categories:
                    continue
                parents = [e.get('crid') for e in g.findall('{*}MemberOf')]
                if job['group_id'] not in parents:
                    continue
                self.schedule('contents', ENDPOINT + '/contents?' + urlencode({'groupId': gid, 'sid': 'cgsid_tv3', 'type': 'ondemand'}), gid, job['category'])

        info = {}
        for p in root.findall('.//{*}ProgramInformation'):
            if p.get('programId'):
                info.setdefault(p.get('programId'), []).append(p)
        for location in root.findall('.//{*}OnDemandProgram'):
            ref = location.find('{*}Program')
            pid = ref.get('crid') if ref is not None else None
            if not pid:
                self.errors.append({'request_index': request['index'], 'issue': 'OnDemandProgram without CRID'})
                continue
            variants = info.get(pid, [])
            titles = list(dict.fromkeys(title(p) for p in variants if title(p)))
            descriptions = list(dict.fromkeys(synopsis(p) for p in variants if synopsis(p)))
            self.occurrences += 1
            record = self.records.setdefault(pid, {
                'source': '3cat', 'crid': pid, 'title': None, 'description': None,
                'title_variants': [], 'description_variants': [],
                'audio_languages': None, 'subtitle_languages': None, 'geo_blocked': None,
                'age_rating': None, 'login_required': None, 'playback_tested': False,
                'categories': [], 'groups': [], 'observations': [],
            })
            if job['group_id'] and job['group_id'] not in record['groups']:
                record['groups'].append(job['group_id'])
            for value in titles:
                if value not in record['title_variants']:
                    record['title_variants'].append(value)
            for value in descriptions:
                if value not in record['description_variants']:
                    record['description_variants'].append(value)
            record['title'] = record['title_variants'][0] if len(record['title_variants']) == 1 else None
            record['description'] = record['description_variants'][0] if len(record['description_variants']) == 1 else None
            record['observations'].append({
                'request_index': request['index'], 'source_url': request['url'],
                'retrieved_at_utc': request['finished_at_utc'], 'response_sha256': request['sha256'],
                'raw_file': request['file'],
                'title': titles[0] if len(titles)==1 else None,
                'description': descriptions[0] if len(descriptions)==1 else None,
                'program_information_present': bool(variants),
                'declared_metadata_language': root.get('{http://www.w3.org/XML/1998/namespace}lang'),
                'serviceIDRef': location.get('serviceIDRef'),
                **{field: text(location, field) for field in ['PublishedDuration','StartOfAvailability','EndOfAvailability','ProgramURL']},
                'program_url_content_type': (location.find('{*}ProgramURL').get('contentType') if location.find('{*}ProgramURL') is not None else None),
                'program_information_xml_variants': list(dict.fromkeys(ET.tostring(p, encoding='unicode') for p in variants)),
                'ondemand_location_xml': ET.tostring(location, encoding='unicode'),
            })

        next_links = []
        for material in root.findall('.//{*}RelatedMaterial'):
            relation = material.find('{*}HowRelated')
            if relation is not None and 'pagination' in relation.get('href', '').lower():
                for uri in material.findall('.//{*}MediaUri'):
                    if uri.text:
                        link = urljoin(request['final_url'], uri.text.strip())
                        next_links.append(link)
                        self.schedule(job['kind'], link, job['group_id'], job['category'])
        if len(groups) >= 20 or len(info) >= 20:
            self.page_notes.append({'request_index': request['index'], 'group_id': job['group_id'],
                                    'group_entries': len(groups), 'program_entries': len(info),
                                    'pagination_links': next_links, 'coverage_note': 'Potential first-page limit; completeness not inferred from absence of links'})
        self.completed.add(request['url'])

    def export(self, base):
        descendants = {gid: {gid} for gid in self.groups}
        changed = True
        while changed:
            changed = False
            for parent, child in self.edges:
                before = len(descendants.setdefault(parent, {parent}))
                descendants[parent].update(descendants.get(child, {child}))
                changed |= len(descendants[parent]) != before
        category_counts = Counter()
        for record in self.records.values():
            record['harvest_run'] = str(self.run.relative_to(base))
            record['categories'] = [dict(c) for gid, c in self.categories.items()
                                    if any(g in descendants.get(gid, set()) for g in record['groups'])]
            for category in record['categories']:
                category_counts[category['id']] += 1
        records = sorted(self.records.values(), key=lambda r: r['crid'])
        conflicts = []
        for record in records:
            fields = {k: record[k+'_variants'] for k in ['title','description'] if len(record[k+'_variants'])>1}
            for field in ['PublishedDuration','StartOfAvailability','EndOfAvailability','ProgramURL','serviceIDRef']:
                values = list(dict.fromkeys(o[field] for o in record['observations']))
                if len(values)>1:
                    fields[field] = values
            if fields:
                conflicts.append({'crid':record['crid'],'fields':fields,
                                  'source_requests':sorted({o['request_index'] for o in record['observations']})})
        save(self.run / 'field_conflicts.json', conflicts)
        remaining = list(self.queue)
        save(self.run / 'pending.json', remaining)
        save(self.run / 'groups.json', {'categories': list(self.categories.values()), 'groups': self.groups, 'edges': self.edges})
        save(self.run / 'katalog.json', records)
        scope = {
            'started_at_utc': self.requests[0]['started_at_utc'] if self.requests else None,
            'finished_at_utc': now(), 'service_ref': 'cgsid_tv3',
            'traversal_completed': not self.stop_reason and not remaining,
            'full_provider_catalogue_confirmed': False,
            'stop_reason': self.stop_reason, 'pending_jobs': len(remaining),
            'request_count': len(self.requests), 'categories_discovered': len(self.categories),
            'categories_fetched': len({r['category'] for r in self.requests if r['kind']=='groups' and r['url'] in self.completed}),
            'groups_discovered_excluding_categories': len(set(self.groups) - set(self.categories) - {'crid://dvb.org/metadata/collections/boxsets/categories'}),
            'content_groups_fetched': len({r['group_id'] for r in self.requests if r['kind']=='contents' and r['url'] in self.completed}),
            'program_occurrences': self.occurrences, 'unique_programs': len(records),
            'duplicate_program_occurrences': self.occurrences-len(records),
            'incomplete_service_reference_programs': sum(any(o['serviceIDRef']=='tag:dvb.org,2023:' for o in r['observations']) for r in records),
            'programs_without_program_information': sum(all(not o['program_information_present'] for o in r['observations']) for r in records),
            'records_with_field_conflicts': len(conflicts),
            'ambiguous_title_records': sum(len(r['title_variants'])>1 for r in records),
            'ambiguous_description_records': sum(len(r['description_variants'])>1 for r in records),
            'programs_per_category': [{**c,'unique_programs':category_counts[gid]} for gid,c in self.categories.items()],
            'pagination_observations': self.page_notes, 'data_errors': self.errors,
            'scope_note': 'All advertised reachable groups for cgsid_tv3 attempted. No invented pagination, no program_info dependency. Whole-provider completeness is unverified.',
        }
        save(self.run / 'summary.json', scope)
        (base / 'search').mkdir(exist_ok=True)
        save(base / 'search/katalog_fuldt.json', records)
        save(base / 'search/katalog_fuldt_status.json', {**scope, 'run': str(self.run.relative_to(base)),
                                                       'catalogue_sha256': hashlib.sha256((base/'search/katalog_fuldt.json').read_bytes()).hexdigest()})
        return scope

    def execute(self, base):
        self.schedule('categories', ENDPOINT + '/categories?' + urlencode({'sid': 'cgsid_tv3'}))
        try:
            while self.queue:
                job = self.queue[0]
                root, request = self.fetch(job)
                self.consume(root, request, job)
                self.queue.popleft()
                if len(self.requests) % 10 == 0 or job['kind']=='categories':
                    print(json.dumps({'requests':len(self.requests),'categories':len(self.categories),
                                      'unique_programs':len(self.records),'pending':len(self.queue)}, ensure_ascii=False), flush=True)
        except (StopHarvest, KeyboardInterrupt) as exc:
            self.stop_reason = str(exc) or 'Interrupted'
        finally:
            result = self.export(base)
            print(json.dumps({k:result[k] for k in ['request_count','categories_discovered','unique_programs','traversal_completed','stop_reason']}, ensure_ascii=False), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path)
    p.add_argument('--pause', type=float, default=0.5)
    p.add_argument('--max-requests', type=int, default=2000)
    p.add_argument('--rebuild', type=Path, help='Rebuild derived exports from an existing run; no network requests')
    args = p.parse_args()
    if args.rebuild:
        run = args.rebuild
        requests = json.loads((run/'requests.json').read_text())
        old_summary = json.loads((run/'summary.json').read_text())
        for filename in ['katalog.json','summary.json']:
            original = run / filename.replace('.json','_initial.json')
            if not original.exists():
                shutil.copyfile(run/filename, original)
        harvest = Harvest(run, existing=True)
        harvest.requests = requests
        harvest.schedule('categories', requests[0]['url'])
        for req in requests:
            if req.get('status') != 200 or req.get('error'):
                break
            harvest.consume(ET.parse(run/req['file']).getroot(), req, req)
            harvest.queue = deque(j for j in harvest.queue if j['url'] != req['url'])
        harvest.stop_reason = old_summary['stop_reason']
        harvest.export(BASE)
        shutil.copyfile(Path(__file__), run/'hoest_3cat_katalog_rebuild.py')
        save(run/'rebuild_provenance.json', {'rebuilt_at_utc':now(), 'network_requests':0,
                                          'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                                          'reason':'Preserve all ProgramInformation variants when a source CRID is repeated'})
        print('Rebuilt from saved XML without network:', run)
        return
    if args.pause < 0.3:
        p.error('Pause must be at least 0.3 seconds')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run = args.output or BASE / 'runs' / stamp
    if run.exists():
        p.error('Output must be a new directory')
    harvest = Harvest(run, args.pause, args.max_requests)
    shutil.copyfile(BASE/'inputs/pilot_dvbi_3cat.xml', run/'service-list-input.xml')
    save(run/'config.json', {'purpose':'Step 1: 3Cat catalogue traversal', 'service_ref':'cgsid_tv3',
                            'input_sha256':hashlib.sha256((run/'service-list-input.xml').read_bytes()).hexdigest(),
                            'pause_seconds':args.pause,'max_requests':args.max_requests,'stop_on':[429,'5xx','network error','invalid XML'],
                            'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    print('RUN',run,flush=True)
    harvest.execute(BASE)


if __name__ == '__main__':
    main()
