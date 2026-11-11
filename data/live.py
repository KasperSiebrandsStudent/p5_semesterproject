"""Explicit live metadata contract; no network, environment mutation or VOD fallback."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

SCHEMA = Path(__file__).parent / 'schemas/live_v1.json'
PROVIDERS = ('3cat', 'ard')
LANGUAGE_ALIASES = {'deu': 'de', 'ger': 'de', 'cat': 'ca', 'spa': 'es', 'eng': 'en',
                    'fra': 'fr', 'fre': 'fr', 'dan': 'da', 'ita': 'it', 'nld': 'nl', 'dut': 'nl'}


def utc(value):
    if not isinstance(value, str):
        raise ValueError('An explicit timezone-aware observation/reference time is required')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Naive timestamps are not permitted')
    return result.astimezone(timezone.utc)


def timestamp(value):
    return utc(value).isoformat().replace('+00:00', 'Z')


def languages(values):
    result = []
    for value in values:
        if not isinstance(value, str) or value.lower() in ('und', 'mul', 'zxx', 'ov'):
            continue
        value = LANGUAGE_ALIASES.get(value.lower(), value)
        if re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*', value) and value not in result:
            result.append(value)
    return result


def web_url(value):
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return None
    parsed = urlsplit(value)
    return value if parsed.scheme in ('https', 'http') and parsed.hostname and not parsed.username and not parsed.password else None


def state_at(record, as_of, stale_hours=36):
    """Re-evaluate time constraints for every search, without changing fetched_at."""
    now = utc(as_of)
    if not math.isfinite(stale_hours) or stale_hours <= 0:
        raise ValueError('stale_hours must be finite and positive')
    start, end = record.get('scheduled_start'), record.get('scheduled_end')
    state = ('ended' if end and now >= utc(end) else
             'upcoming' if start and now < utc(start) else
             'within_scheduled_window' if start and end else 'unknown')
    reasons = [r for r in record.get('recommendation_exclusion_reasons', [])
               if r not in ('event_ended', 'source_metadata_expired')]
    if record['live_kind'] == 'event':
        if state == 'ended':
            reasons.append('event_ended')
        expiry = record.get('metadata_available_to')
        if expiry and now >= utc(expiry):
            reasons.append('source_metadata_expired')
    age = (now - utc(record['retrieved_at'])).total_seconds()
    return dict(record, temporal_status=state, status_evaluated_at=timestamp(as_of),
                freshness_status='stale' if age > stale_hours * 3600 else 'fresh' if age >= -300 else 'unknown',
                recommendation_eligible=not reasons,
                recommendation_exclusion_reasons=list(dict.fromkeys(reasons)))


def record(provider, system, source_id, kind, title, source_url, retrieved_at, as_of):
    row = dict(id=f'live:{provider}:{system}:{source_id}', source_psm=provider,
               source_system=system, source_id=source_id, content_scope='live', live_kind=kind,
               title=title, description=None, categories=[], audio_languages=[], subtitle_languages=[],
               duration_s=None, age_min=None, service_id=None, service_name=None,
               scheduled_start=None, scheduled_end=None, metadata_available_to=None,
               temporal_status='unknown', status_evaluated_at=timestamp(as_of),
               programme_url=None, links=[], playback_tested=False, asset_type=None,
               source_url=source_url, retrieved_at=timestamp(retrieved_at), provenance=[],
               geo={'restricted': None, 'scope': 'unknown'}, quality_status='verified',
               recommendation_eligible=True, recommendation_exclusion_reasons=[], raw={})
    return row


def validate_records(rows):
    from jsonschema import Draft202012Validator, FormatChecker
    validator = Draft202012Validator(json.loads(SCHEMA.read_text()), format_checker=FormatChecker())
    seen = set()
    for row in rows:
        validator.validate(row)
        expected = f"live:{row['source_psm']}:{row['source_system']}:{row['source_id']}"
        if row['id'] != expected or row['id'] in seen:
            raise ValueError('Live identity is invalid or duplicated')
        seen.add(row['id'])
        if not web_url(row['source_url']) or not row['provenance']:
            raise ValueError('Live source evidence is required')
        if row['duration_s'] is not None and not math.isfinite(row['duration_s']):
            raise ValueError('Live duration must be finite')
        for proof in row['provenance']:
            if proof['file'].startswith('/') or '..' in proof['file'].split('/') or not web_url(proof['url']):
                raise ValueError('Invalid live provenance path or URL')
        for field in ('scheduled_start', 'scheduled_end', 'metadata_available_to'):
            if row[field] is not None:
                utc(row[field])
        if row['scheduled_start'] and row['scheduled_end'] and utc(row['scheduled_end']) <= utc(row['scheduled_start']):
            raise ValueError('Live event end must follow its start')
        if row['live_kind'] == 'channel' and row['duration_s'] is not None:
            raise ValueError('A channel has no finite programme duration')
        if row['recommendation_eligible'] != (not row['recommendation_exclusion_reasons']):
            raise ValueError('Live eligibility conflicts with exclusion reasons')
    if not seen:
        raise ValueError('An empty live catalogue cannot be activated')


def read_live_catalogue(path):
    path = Path(path)
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    validate_records(rows)
    if (path.parent / 'schema.json').read_bytes() != SCHEMA.read_bytes():
        raise ValueError('Unsupported live schema; refusing a weakened dataset contract')
    result = {}
    for row in rows:
        result.setdefault(row['source_psm'], []).append(dict(row, uid=row['id'], source=row['source_psm'], file=path.name))
    return result


def write_catalogue(rows, output):
    validate_records(rows)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    (output / 'catalogue.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False, allow_nan=False) + '\n' for r in rows))
    (output / 'schema.json').write_bytes(SCHEMA.read_bytes())
    return output
