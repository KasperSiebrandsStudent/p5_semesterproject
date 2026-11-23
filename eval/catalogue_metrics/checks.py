"""Pure scoring functions; no model calls, retrieval or database writes."""
from collections import Counter, defaultdict
import hashlib
import json
import re
import unicodedata

SEARCH_FIELDS = {'title', 'description', 'genres', 'keywords'}


def normalized(value):
    text = unicodedata.normalize('NFKD', str(value or '').casefold())
    return ' '.join(re.findall(r'\w+', ''.join(c for c in text if not unicodedata.combining(c))))


def evidence_digest(movie, fields):
    return hashlib.sha256(json.dumps({k: movie.get(k) for k in fields},
                                    sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def display_title(title):
    return re.sub(r'^T\d+xC\d+(?:\s*[-–]\s*|$)', '', title or '').strip()


def resolve_target(target, movies, fields):
    # UIDs based on integer database positions can change between builds. Never
    # trust the recorded UID alone, nor a generic episode title without evidence.
    matches = [m for m in movies
               if str(m.get('source')).casefold() == target['source'].casefold()
               and normalized(display_title(m.get('title'))) == normalized(display_title(target['snapshot_title']))
               and evidence_digest(m, fields) == target['evidence_sha256']]
    return {'status': 'verified' if len(matches) == 1 else 'absent_or_changed' if not matches else 'ambiguous',
            'matching_uids': [m['uid'] for m in matches]}


def check_route(case, route):
    gold = case['expected']
    filters = route.get('filters') or {}
    missing, wrong = [], {}
    for key, value in gold['filters'].items():
        if key not in filters:
            missing.append(key)
        elif (str(filters[key]).strip() != str(value) if key == 'max_duration_minutes'
              else str(filters[key]).strip().casefold() != str(value).strip().casefold()):
            wrong[key] = {'expected': value, 'actual': filters[key]}
    # Search topics are reviewed separately. Extra hard constraints may exclude
    # a valid programme, even when every requested field was preserved.
    unexpected = {k: v for k, v in filters.items()
                  if k not in SEARCH_FIELDS and k not in gold['filters']}
    title = gold.get('title')
    search_text = ' '.join(str(route.get('query') or '') if k == 'query' else str(filters.get(k) or '')
                           for k in ['query', 'title', 'description', 'keywords'])
    title_ok = normalized(title) in normalized(search_text) if title else None
    if not title and filters.get('title'):
        unexpected['title'] = filters['title']
    tool_ok = route.get('tool') == gold['tool']
    constraint_ok = not (missing or wrong or unexpected)
    return {'tool_pass': tool_ok, 'constraints_pass': constraint_ok,
            'title_preserved': title_ok, 'missing': missing, 'wrong': wrong, 'unexpected': unexpected,
            'structured_pass': tool_ok and constraint_ok and title_ok is not False,
            'topic_review': 'pending' if case['category'] == 'content_clue' else 'not_required'}


def validate_dataset(data):
    cases, targets = data['cases'], data['targets']
    assert len(cases) == data['question_count'] == 100
    assert len(targets) == data['pair_count'] == 50
    assert len({c['id'] for c in cases}) == 100
    assert len({t['target_id'] for t in targets}) == 50
    assert len({(t['source'], t['source_id']) for t in targets}) == 50
    assert Counter(t['source'] for t in targets) == {'ARD': 25, '3CAT': 25}
    by_target = {t['target_id']: t for t in targets}
    pairs = defaultdict(list)
    for case in cases:
        target = by_target[case['target_id']]
        assert case['pair_id'] == case['target_id']
        assert case['expected']['tool'] == 'search_db'
        assert case['expected']['filters']['source'] == target['source']
        for key, field in [('audio_language', 'audio_languages'), ('subtitle_language', 'subtitle_languages')]:
            if key in case['expected']['filters']:
                assert case['expected']['filters'][key] in target['evidence'][field], case['id']
        maximum = case['expected']['filters'].get('max_duration_minutes')
        if maximum:
            assert target['evidence']['duration'] <= maximum * 60, case['id']
        pairs[case['pair_id']].append(case)
    for pair in pairs.values():
        assert {c['language'] for c in pair} == {'da', 'en'} and len(pair) == 2
        assert pair[0]['expected'] == pair[1]['expected']
    return {'questions': len(cases), 'pairs': len(pairs), 'targets': len(targets)}


def summarize(rows):
    groups = {}
    for language in ['da', 'en']:
        selected = [r for r in rows if r['language'] == language]
        scored = [r for r in selected if r.get('retrieval', {}).get('status') in
                  {'searched', 'not_searched', 'unsupported_live_route'}]
        groups[language] = {'questions': len(selected), 'errors': sum('error' in r for r in selected),
                            'tool_correct': sum(r.get('check', {}).get('tool_pass', False) for r in selected),
                            'structured_correct': sum(r.get('check', {}).get('structured_pass', False) for r in selected),
                            'topic_review_pending': sum(r.get('check', {}).get('topic_review') == 'pending' for r in selected),
                            'retrieval_scored': len(scored),
                            'known_target_hit_at_5': sum(r['retrieval']['hit_at_5'] for r in scored)}
    pairs = defaultdict(dict)
    for row in rows:
        pairs[row['pair_id']][row['language']] = row
    comparisons = []
    for pair_id, pair in pairs.items():
        if set(pair) != {'da', 'en'}:
            continue
        da, en = pair['da'], pair['en']
        comparisons.append({'pair_id': pair_id,
                            'both_structured_correct': all(r.get('check', {}).get('structured_pass', False) for r in [da, en]),
                            'structured_disagreement': da['check']['structured_pass'] != en['check']['structured_pass'],
                            'da_search': da.get('route'), 'en_search': en.get('route'),
                            'same_top_5_order': (da.get('retrieval', {}).get('returned_uids') == en.get('retrieval', {}).get('returned_uids'))
                            if all(r.get('retrieval', {}).get('status') == 'searched' for r in [da, en]) else None})
    return {'by_language': groups, 'pairs': comparisons,
            'warning': 'Structured checks do not score topic translation or answer correctness. Known-target hit@5 uses incomplete relevance labels.'}
