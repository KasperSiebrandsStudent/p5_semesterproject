"""Normalize proven live responses from an existing ARD capture; never fetch media."""
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from data.collectors.ard_quality import validate_exceptions
from data.live import record, state_at, languages, timestamp, web_url, validate_records
from data.minio_store import sha256


def normalize(root, as_of):
    root = Path(root)
    progress = json.loads((root / 'progress.json').read_text())
    if not progress.get('completed') or progress.get('stop_reason') or progress.get('failures'):
        raise ValueError('Incomplete ARD source capture')
    validate_exceptions(root, progress)
    logs = {r['file']: r for r in map(json.loads, (root / 'requests.jsonl').read_text().splitlines())}
    catalogue = {r['source_id']: r for r in json.loads((root / 'katalog.json').read_text())}
    excluded = json.loads((root / 'excluded_live.json').read_text())
    rows = []

    def evidence(file, role):
        if not re.fullmatch(r'raw/\d{6}\.json', file):
            raise ValueError('Unsafe ARD evidence path')
        info = logs[file]
        path = root / file
        if info['status'] != 200 or path.stat().st_size != info['bytes'] or sha256(path) != info['sha256']:
            raise ValueError('ARD live evidence checksum/status mismatch')
        return dict(file='raw/ard/' + file, url=info['url'], retrieved_at=timestamp(info['fetched_at']),
                    sha256=info['sha256'], role=role)

    for item in excluded:
        source_id, file = item['source_id'], item['source_file']
        proof = evidence(file, 'ard_live_player')
        data = json.loads((root / file).read_text())
        widget = next(w for w in data['widgets'] if w.get('type') == 'player_live')
        kind = 'channel' if item['core_asset_type'] == 'PERMANENT_LIVESTREAM' else 'event'
        row = record('ard', 'mediathek', source_id, kind, widget.get('title'),
                     proof['url'], proof['retrieved_at'], as_of)
        row['provenance'] = [proof]
        observations = catalogue[source_id]['observations']
        row['categories'] = list(dict.fromkeys(o['category'] for o in observations if o.get('category')))
        for observed in dict.fromkeys(o['source_file'] for o in observations):
            row['provenance'].append(evidence(observed, 'ard_live_discovery'))
        row['description'] = widget.get('synopsis') or None
        row['asset_type'] = data['coreAssetType']
        service = widget.get('publicationService') or {}
        row.update(service_id=service.get('id'), service_name=service.get('name'))
        media = (widget.get('mediaCollection') or {}).get('embedded') or {}
        meta = media.get('meta') or {}
        variants = [v for s in media.get('streams') or [] for v in s.get('media') or []]
        row['audio_languages'] = languages(a.get('languageCode') for v in variants for a in v.get('audios') or [])
        subtitles = (media.get('subtitles') or []) + [t for v in variants for t in v.get('subtitles') or []]
        row['subtitle_languages'] = languages(t.get('languageCode') for t in subtitles)
        rating = re.fullmatch(r'FSK(\d+)', widget.get('maturityContentRating') or '')
        row['age_min'] = int(rating[1]) if rating and int(rating[1]) <= 18 else None
        if kind == 'event':
            duration = meta.get('durationSeconds')
            if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration >= 0:
                row['duration_s'] = duration
            # availableTo is retained as metadata expiry, not invented as a broadcast schedule.
            ends = [timestamp(x) for x in (widget.get('availableTo'), meta.get('availableToDateTime')) if x]
            if ends and len(set(ends)) == 1:
                row['metadata_available_to'] = ends[0]
            elif len(set(ends)) > 1:
                row['recommendation_exclusion_reasons'].append('conflicting_metadata_expiry')
        restricted = [v for v in (widget.get('geoblocked'), media.get('isGeoBlocked')) if isinstance(v, bool)]
        row['geo']['restricted'] = restricted[0] if restricted and len(set(restricted)) == 1 else None
        for container in (data.get('links') or {}, widget.get('links') or {}):
            for link in container.values():
                url = web_url(link.get('href')) if isinstance(link, dict) else None
                if url and urlsplit(url).hostname in ('ardmediathek.de', 'www.ardmediathek.de'):
                    row['programme_url'] = row['programme_url'] or url
                    row['links'].append(dict(url=url, kind='programme_page', source_ref=proof['file']))
        for variant in variants:
            url = web_url(variant.get('url'))
            if url:
                row['links'].append(dict(url=url, kind='stream', source_ref=proof['file']))
        row['raw'] = {'core_asset_type': data['coreAssetType'],
                      'broadcasted_on': widget.get('broadcastedOn'),
                      'media_broadcasted_on': meta.get('broadcastedOnDateTime'),
                      'widget_available_to': widget.get('availableTo'),
                      'media_available_to': meta.get('availableToDateTime'),
                      'schedule_mapping': 'unverified; broadcastedOn is not assumed to be event start'}
        evaluated = state_at(row, as_of)
        evaluated.pop('freshness_status')  # Derived at search time, not immutable source metadata.
        rows.append(evaluated)
    validate_records(rows)
    return rows
