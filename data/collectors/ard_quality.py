"""Evidence-backed VOD exclusions and an explicit, bounded quarantine policy."""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

POLICY = Path(__file__).with_name('ard_quarantine.json')
LIVE_TYPES = {'PERMANENT_LIVESTREAM', 'EVENT_LIVESTREAM'}


def live_exclusion(data, source_id, source_file):
    players = [w for w in data.get('widgets', []) if str(w.get('type', '')).startswith('player_')]
    if (data.get('coreAssetType') in LIVE_TYPES and len(players) == 1
            and players[0].get('type') == 'player_live' and players[0].get('id') == source_id):
        return {'source_id': source_id, 'source_file': source_file,
                'reason': 'verified_live_outside_vod_scope', 'core_asset_type': data['coreAssetType'],
                'widget_type': 'player_live'}
    return None


def quarantine_failure(source_id, status, attempts, source_file, request_url):
    policy = json.loads(POLICY.read_text())
    for rule in policy['items']:
        if (source_id == rule['source_id'] and status == rule['http_status']
                and attempts >= rule['minimum_attempts']):
            return {'source_id': source_id, 'source_file': source_file, 'request_url': request_url,
                    'http_status': status, 'attempts': attempts, 'reason': rule['reason']}
    return None


def validate_exceptions(root, progress):
    root = Path(root)
    def read(name):
        path = root / name
        return json.loads(path.read_text()) if path.exists() else []
    excluded, quarantined = read('excluded_live.json'), read('quarantine.json')
    if len(excluded) != progress.get('excluded_live', 0) or len(quarantined) != progress.get('quarantined_details', 0):
        raise ValueError('ARD exception counts do not match evidence')
    policy = json.loads(POLICY.read_text())
    if len(quarantined) > policy['max_items']:
        raise ValueError('ARD quarantine exceeds approved item limit')
    if not excluded and not quarantined:
        return {'excluded_live': 0, 'quarantine': []}
    logs = read_json_lines(root / 'requests.jsonl')
    by_file = {r['file']: r for r in logs}
    catalogue = {r['source_id']: r for r in read('katalog.json')}
    seen = set()
    for record, expected_status in [(r, 'excluded_live') for r in excluded] + [(r, 'quarantined') for r in quarantined]:
        identifier = record['source_id']
        if identifier in seen or catalogue.get(identifier, {}).get('detail_status') != expected_status:
            raise ValueError('ARD exception identity/status mismatch')
        seen.add(identifier)
        file = record.get('source_file', '')
        if not re.fullmatch(r'raw/\d{6}\.json', file):
            raise ValueError('Invalid ARD exception response path')
        entry = by_file[file]
        body = (root / file).read_bytes()
        if (hashlib.sha256(body).hexdigest() != entry.get('sha256') or len(body) != entry.get('bytes')
                or urlsplit(entry['url']).path.rsplit('/', 1)[-1] != identifier):
            raise ValueError('ARD exception response evidence mismatch')
        if expected_status == 'excluded_live':
            expected = live_exclusion(json.loads(body), identifier, file)
            if entry.get('status') != 200 or expected != record:
                raise ValueError('ARD live exclusion is not verified')
        else:
            attempts = sum(r.get('kind') == 'programme' and r['url'] == entry['url']
                           and r.get('status') == entry.get('status') for r in logs)
            expected = quarantine_failure(identifier, entry.get('status'), attempts, file, entry['url'])
            if expected != record:
                raise ValueError('ARD quarantine is not approved or lacks retry evidence')
    return {'excluded_live': len(excluded), 'quarantine': quarantined}


def read_json_lines(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
