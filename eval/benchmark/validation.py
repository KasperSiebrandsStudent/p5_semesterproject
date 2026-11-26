"""Preflight evidence checks. Never change the catalogue or call a model."""

import hashlib
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from config import load_yaml


def missing_title_evidence(cases, search):
    """Check invented title cases against the loaded source indexes."""
    indexes = getattr(search, 'indexes', {}) or {}
    evidence = {}
    for case in cases:
        if case.get('category') != 'no_results' or not case.get('expected_no_results'):
            continue
        source = str((case.get('expected_filters') or {}).get('source', ''))
        quoted = re.search(r'"([^"]+)"', case.get('question') or '')
        title = quoted.group(1) if quoted else ''
        index = next((value for key, value in indexes.items() if key.casefold() == source.casefold()), None)
        if index is None or not title:
            evidence[case['id']] = {'source': source, 'title': title, 'verified': False, 'matches': []}
            continue
        wanted = re.findall(r'\w+', title.casefold())
        matches = []
        for movie in index.movies:
            actual = re.findall(r'\w+', str(movie.get('title') or '').casefold())
            if wanted and any(actual[i:i + len(wanted)] == wanted for i in range(len(actual) - len(wanted) + 1)):
                matches.append({'uid': movie.get('uid'), 'title': movie.get('title')})
        evidence[case['id']] = {'source': source, 'title': title, 'verified': not matches, 'matches': matches}
    return evidence


def training_overlap(cases):
    """Check the current generator and any available actual training JSONL.

    Generated examples are not proof of a deployed model's training history.
    Record which checks were possible instead of claiming an absent artifact
    was checked.
    """
    from config import project_path
    from finetune.build_dataset import build_splits, question_key
    from finetune.common import load_config, read_jsonl

    config = load_config()
    generated = build_splits(config['dataset'])
    checks = {'current_generated_train': generated['train'],
              'current_generated_validation': generated['val']}
    artifacts = {}
    for split in ('train', 'val'):
        path = project_path(config['data_dir']) / f'{split}.jsonl'
        if path.is_file():
            checks[f'saved_{split}'] = read_jsonl(path)
            artifacts[split] = hashlib.sha256(path.read_bytes()).hexdigest()
    matches = {}
    for name, examples in checks.items():
        keys = {question_key(example['question']) for example in examples}
        matches[name] = [case['id'] for case in cases if question_key(case['question']) in keys]
    return {'matches': matches, 'saved_training_sha256': artifacts,
            'actual_training_artifacts_available': bool(artifacts),
            'note': 'Current generated splits do not establish the deployed model training history.'}


def live_evidence(cases, guides):
    """Find verified airings for every positive live case in the frozen guide.

    Check the recorded facts independently of the retrieval matcher. Missing
    end time, identity or requested metadata is not evidence of a match.
    Record cases without a verified match for review; do not relabel them as negatives.
    """
    local = ZoneInfo(load_yaml('psm.yaml').get('epg_timezone', 'Europe/Berlin'))
    def moment(value):
        try:
            time = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
            return time if time.tzinfo else time.replace(tzinfo=local)
        except ValueError:
            return None

    evidence, missing = {}, []
    supported = {'source', 'channel', 'live', 'audio_language', 'subtitle_language', 'max_duration_minutes'}
    for case in cases:
        if case.get('category') != 'live':
            continue
        filters = case.get('expected_filters') or {}
        if set(filters) - supported:
            raise ValueError(f"Unsupported live gold filters in {case['id']}: {sorted(set(filters) - supported)}")
        source = str(filters.get('source', '')).casefold()
        when = moment(filters.get('live'))
        matches = []
        records = next((v for k, v in guides.items() if k.casefold() == source), [])
        for record in records:
            start, end = moment(record.get('start_time')), moment(record.get('end_time'))
            identity = record.get('uid') or record.get('id')
            if not (identity and record.get('title') and when and start and end and start <= when < end):
                continue
            if str(record.get('source', '')).casefold() != source:
                continue
            if str(record.get('channel', '')).casefold() != str(filters.get('channel', '')).casefold():
                continue
            languages_ok = True
            for requested, field in (('audio_language', 'audio_languages'), ('subtitle_language', 'subtitle_languages')):
                if requested in filters:
                    available = {str(v).casefold() for v in record.get(field) or []}
                    if str(filters[requested]).casefold() not in available:
                        languages_ok = False
            if not languages_ok:
                continue
            if 'max_duration_minutes' in filters:
                try:
                    duration = float(record['duration'])
                    if not 0 < duration <= float(filters['max_duration_minutes']) * 60:
                        continue
                except (KeyError, TypeError, ValueError):
                    continue
            # An existing title label must still describe the current event.
            titles = case.get('expected_titles') or {}
            if titles and not any(t.casefold() in record['title'].casefold() for t in titles):
                continue
            matches.append(record)
        evidence[case['id']] = {'filters': filters, 'timezone': str(local), 'programmes': matches}
        if case.get('expected_no_results'):
            if matches:
                raise ValueError(f"Negative live case {case['id']} has matching airings")
        elif not matches:
            missing.append(case['id'])
    return {'cases': evidence, 'missing_positive_cases': missing}
