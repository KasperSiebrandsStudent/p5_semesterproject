"""Explain router errors against independent gold, without calling a model."""

from collections import Counter, defaultdict
import math
from statistics import median

from eval.metrics import route_score, tool_confusion
from finetune.common import normalise
from models.tool import TOOLS

TEXT_FIELDS = {'query', 'genres', 'keywords', 'description'}
SCHEMAS = {tool['function']['name']: tool['function']['parameters']['properties'] for tool in TOOLS}


def requirement_value(field, value, arguments):
    if field == 'channel':
        from data.psm.live import resolve_channels
        found = resolve_channels(value)
        source = arguments.get('source')
        if source:
            found = {(provider, name) for provider, name in found if provider == normalise(source)}
        if len(found) == 1:
            return normalise(next(iter(found))[1])
    if field == 'live':
        from models.query_builder import normalize_live_time
        return normalise(normalize_live_time(value))
    return normalise(value)


def canonical(call, *, requirements=False):
    if not call:
        return None
    return {'name': call.get('name'), 'arguments': {
        key: requirement_value(key, value, call.get('arguments') or {}) if requirements else normalise(value)
        for key, value in (call.get('arguments') or {}).items()
        if not requirements or key not in TEXT_FIELDS}}


def call_errors(call):
    """Validate the parsed representation (Ollama serialisation turns numbers into strings)."""
    if not call:
        return ['no_call']
    schema = SCHEMAS.get(call.get('name'))
    if schema is None:
        return ['unknown_tool']
    errors = []
    for key, value in (call.get('arguments') or {}).items():
        if key not in schema:
            errors.append(f'unknown_field:{key}')
            continue
        spec = schema[key]
        if spec['type'] in ('number', 'integer'):
            try:
                number = float(value)
                valid = (not isinstance(value, bool) and math.isfinite(number)
                         and (spec['type'] != 'integer' or number.is_integer())
                         and number >= spec.get('minimum', -math.inf)
                         and number <= spec.get('maximum', math.inf))
            except (TypeError, ValueError):
                valid = False
        else:
            valid = isinstance(value, str) and bool(value.strip())
        if not valid:
            errors.append(f'invalid_value:{key}')
    return errors


def field_diff(expected, got):
    exp = (canonical(expected, requirements=True) or {}).get('arguments', {})
    out = (canonical(got, requirements=True) or {}).get('arguments', {})
    return {'missing': {key: exp[key] for key in exp.keys() - out.keys()},
            'extra': {key: out[key] for key in out.keys() - exp.keys()},
            'changed': {key: {'expected': exp[key], 'got': out[key]}
                        for key in exp.keys() & out.keys() if exp[key] != out[key]}}


def assess(expected, got):
    # Keep the established lexical exact/F1 definitions; add explicit diagnostics.
    scores = route_score(expected, got)
    errors = call_errors(got)
    changes = field_diff(expected, got)
    scores.update(valid=not errors, requirements_exact=(scores['tool'] and not errors
                  and not any(changes.values())))
    return {'scores': scores, 'errors': errors, 'fields': changes}


def rows_from_cases(data):
    rows, seen = [], set()
    for pair in data.get('pairs', []):
        if pair['id'] in seen or set(pair['questions']) != {'da', 'en'}:
            raise ValueError('Each pair needs a unique ID and exactly da/en questions')
        seen.add(pair['id'])
        if call_errors(pair['call']):
            raise ValueError(f"Invalid gold call: {pair['id']}")
        for language, question in pair['questions'].items():
            if not isinstance(question, str) or not question.strip():
                raise ValueError(f"Empty question: {pair['id']}")
            rows.append({'id': f"{pair['id']}_{language}", 'pair_id': pair['id'],
                         'language': language, 'question': question, 'kind': pair['kind'],
                         'call': pair['call'], 'reason': pair['reason'],
                         'text_review': pair['text_review'], 'regression': pair.get('regression', False)})
    if not rows:
        raise ValueError('No question pairs')
    return rows


def latency(values):
    values = sorted(value for value in values if value is not None)
    return {'n': len(values), 'p50_seconds': median(values) if values else None,
            'p95_seconds': values[math.ceil(.95 * len(values)) - 1] if values else None}


def intent_correct(row, stage):
    if not row['assessment'][stage]['scores']['requirements_exact']:
        return False
    review = row['text_review']
    if not review['required']:
        return True
    return (review.get(stage) or {}).get('correct')


def apply_reviews(report, reviews):
    if reviews.get('run_id') != report['run_id'] or not reviews.get('reviewer'):
        raise ValueError('Review needs this run ID and an identified reviewer')
    rows = {f"{row['id']}#{row['repeat']}": row for row in report['records']}
    for key, judgments in reviews['judgments'].items():
        if key not in rows or not rows[key]['text_review']['required']:
            raise ValueError(f'Unknown or inapplicable review: {key}')
        for stage, judgment in judgments.items():
            if stage not in ('raw', 'final') or not isinstance(judgment.get('correct'), bool) or not judgment.get('reason'):
                raise ValueError(f'Review needs stage, boolean correct and reason: {key}')
            rows[key]['text_review'][stage] = dict(judgment, reviewer=reviews['reviewer'])
        rows[key]['text_review']['status'] = ('reviewed' if all(stage in rows[key]['text_review'] for stage in ('raw', 'final'))
                                              else 'partially_reviewed')
    report['audit'] = summarize(report['records'])
    return report


def summarize(records):
    stages = {}
    for stage in ('raw', 'final'):
        groups, confusion, fields = defaultdict(list), [], defaultdict(Counter)
        for row in records:
            assessment = row['assessment'][stage]
            confusion.append((row['expected'], row[stage]))
            for group in ('all', f"language:{row['language']}", f"kind:{row['kind']}"):
                groups[group].append(assessment['scores'])
            for change, values in assessment['fields'].items():
                fields[change].update(values.keys())
        scores = {group: dict({key: sum(float(s[key]) for s in samples) / len(samples)
                               for key in samples[0]}, n=len(samples))
                  for group, samples in groups.items()}
        stages[stage] = {'scores': scores, 'fields': dict(fields),
                         'confusion': [{'expected': exp, 'got': got, 'count': n}
                                       for (exp, got), n in sorted(tool_confusion(confusion).items(), key=str)]}
    pairs = []
    by_pair = defaultdict(dict)
    for row in records:
        by_pair[(row['repeat'], row['pair_id'])][row['language']] = row
    for (repeat, pair_id), langs in by_pair.items():
        if set(langs) != {'da', 'en'}:
            continue
        pair = {'pair_id': pair_id, 'repeat': repeat}
        for stage in ('raw', 'final'):
            da, en = langs['da'], langs['en']
            # No-call/no-call is not counted as successful agreement.
            pair[stage] = {'requirements_agree': bool(da[stage] and en[stage]) and
                          canonical(da[stage], requirements=True) == canonical(en[stage], requirements=True),
                          'both_requirements_correct': all(langs[lang]['assessment'][stage]['scores']['requirements_exact']
                                                           for lang in ('da', 'en'))}
        for stage in ('raw', 'final'):
            values = [intent_correct(langs[lang], stage) for lang in ('da', 'en')]
            pair[stage]['both_intents_correct'] = (False if False in values else None if None in values else True)
        pairs.append(pair)
    changes = Counter()
    for row in records:
        before, after = (row['assessment'][stage]['scores']['requirements_exact'] for stage in ('raw', 'final'))
        label = ('repaired' if not before and after else 'regressed' if before and not after
                 else 'changed_still_incorrect' if canonical(row['raw']) != canonical(row['final']) and not after
                 else 'changed_correct' if after and canonical(row['raw']) != canonical(row['final'])
                 else 'unchanged_correct' if after else 'unchanged_incorrect')
        changes[label] += 1
    stability = []
    by_question = defaultdict(list)
    for row in records:
        by_question[row['id']].append(row)
    for identifier, samples in by_question.items():
        if len(samples) > 1:
            stability.append({'id': identifier, 'n': len(samples), **{
                stage: all(sample[stage] is not None for sample in samples) and
                       len({str(sorted((canonical(sample[stage]) or {}).get('arguments', {}).items())) +
                            str((sample[stage] or {}).get('name')) for sample in samples}) == 1
                for stage in ('raw', 'final')}})
    intents = {}
    for stage in ('raw', 'final'):
        values = [intent_correct(row, stage) for row in records]
        known = [value for value in values if value is not None]
        intents[stage] = {'total': len(values), 'assessed': len(known), 'correct': sum(known),
                          'coverage': len(known) / len(values) if values else None,
                          'accuracy': sum(known) / len(values) if values and len(known) == len(values) else None}
    return {'intent_scores': intents, 'stages': stages, 'pairs': pairs, 'rule_effects': dict(changes),
            'stability': stability, 'errors': sum(row['error'] is not None for row in records),
            'latency': {'model': latency([r['model_seconds'] for r in records if not r['error']]),
                        'route': latency([r['seconds'] for r in records if not r['error']])}}
