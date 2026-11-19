"""Offline filter audit with separate applied filters and explicit expected requirements.

This module never infers expected requirements from the router. It does not
change retrieval or claim that metadata completeness is independently verified.
"""
from collections import Counter
import math

from models.query_builder import load_template, to_number


TEMPLATE = load_template()
LANGUAGE_FIELDS = {'audio_language': 'audio_languages', 'subtitle_language': 'subtitle_languages'}
SUPPORTED_FIELDS = {'source', 'max_duration_minutes', *LANGUAGE_FIELDS}


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        number = to_number(value)
    except OverflowError:
        return None
    return number if number is not None and math.isfinite(number) else None


def _normal(field, value):
    if field == 'max_duration_minutes':
        number = _number(value)
        return number if number is not None else value
    return value.strip().casefold() if isinstance(value, str) else value


def _invalid_filters(filters):
    errors = []
    for field, value in filters.items():
        if field == 'max_duration_minutes':
            spec = TEMPLATE[field]
            minimum, maximum = int(spec.get('minimum', 1)), int(spec.get('maximum', 600))
            number = _number(value)
            if number is None or not number.is_integer() or not minimum <= number <= maximum:
                errors.append({'field': field, 'value': value, 'reason': 'invalid_duration_limit',
                               'minimum': minimum, 'maximum': maximum})
        elif field in SUPPORTED_FIELDS and (not isinstance(value, str) or not value.strip()):
            errors.append({'field': field, 'value': value, 'reason': 'expected_nonempty_string'})
    return errors


def _check(record, field, wanted):
    key = LANGUAGE_FIELDS.get(field, 'duration' if field == 'max_duration_minutes' else field)
    actual = record.get(key)
    if field not in SUPPORTED_FIELDS:
        status, reason = 'unknown', 'unsupported_filter'
    elif actual is None or (isinstance(actual, str) and not actual.strip()) or actual == [] or actual == ():
        status, reason = 'unknown', 'missing_metadata'
    elif field in LANGUAGE_FIELDS:
        if not isinstance(actual, (list, tuple)) or not all(isinstance(code, str) and code.strip() for code in actual):
            status, reason = 'unknown', 'invalid_metadata'
        else:
            status = 'match' if wanted.strip().casefold() in [code.strip().casefold() for code in actual] else 'violation'
            reason = 'value_match' if status == 'match' else 'value_mismatch'
    elif field == 'max_duration_minutes':
        number = _number(actual)
        if number is None or number <= 0:
            status, reason = 'unknown', 'invalid_metadata'
        else:
            status = 'match' if number <= _number(wanted) * 60 else 'violation'
            reason = 'value_match' if status == 'match' else 'value_mismatch'
    elif not isinstance(actual, str):
        status, reason = 'unknown', 'invalid_metadata'
    else:
        status = 'match' if _normal(field, actual) == _normal(field, wanted) else 'violation'
        reason = 'value_match' if status == 'match' else 'value_mismatch'
    return {'field': field, 'wanted': wanted, 'actual': actual, 'status': status, 'reason': reason}


def _summary(records, filters):
    result = {'returned': len(records), 'filters': filters, 'counts': None,
              'verified_share': None, 'violation_share': None, 'unknown_share': None,
              'unsupported_fields': sorted(set(filters) - SUPPORTED_FIELDS), 'rows': []}
    errors = _invalid_filters(filters)
    if errors:
        return dict(result, status='invalid_filters', validation_errors=errors)
    if not filters:
        return dict(result, status='not_applicable')
    counts = Counter()
    for index, record in enumerate(records):
        checks = [_check(record, field, wanted) for field, wanted in filters.items()]
        statuses = {check['status'] for check in checks}
        status = 'violation' if 'violation' in statuses else 'unknown' if 'unknown' in statuses else 'match'
        counts[status] += 1
        result['rows'].append({'index': index, 'uid': record.get('uid'),
                               'source_id': record.get('source_id'), 'status': status, 'checks': checks})
    result['counts'] = {key: counts[key] for key in ('match', 'violation', 'unknown')}
    if records:
        result.update(verified_share=counts['match'] / len(records),
                      violation_share=counts['violation'] / len(records),
                      unknown_share=counts['unknown'] / len(records))
    return dict(result, status='evaluated' if records else 'empty_results')


def evaluate_filters(records, applied_filters, expected_filters=None, *, known_match_uids=None,
                     scope='provided_records'):
    """Audit a stated pool; expected_filters must be supplied independently by the evaluator.

    None means unknown expected requirements. {} means explicitly no hard
    requirements. Known-match recall uses exact snapshot-scoped UIDs only.
    """
    records = list(records)
    if not all(isinstance(record, dict) for record in records):
        raise ValueError('Records must be dictionaries')
    if not isinstance(applied_filters, dict) or (expected_filters is not None and not isinstance(expected_filters, dict)):
        raise ValueError('Filters must be dictionaries; expected filters may be None')
    applied = _summary(records, applied_filters)
    expected, changes = {'status': 'not_evaluated', 'reason': 'expected_filters_not_supplied'}, None
    if expected_filters is not None:
        expected = _summary(records, expected_filters)
        changes = {
            'missing': {field: value for field, value in expected_filters.items() if field not in applied_filters},
            'changed': {field: {'expected': value, 'applied': applied_filters[field]}
                        for field, value in expected_filters.items() if field in applied_filters
                        and _normal(field, value) != _normal(field, applied_filters[field])},
            'extra': {field: value for field, value in applied_filters.items() if field not in expected_filters},
        }
    recall = {'value': None, 'reason': 'known_match_uids_not_supplied'}
    if known_match_uids is not None:
        if isinstance(known_match_uids, str):
            raise ValueError('Known match UIDs must be a collection of nonempty strings')
        known_match_uids = list(known_match_uids)
        if not all(isinstance(uid, str) and uid for uid in known_match_uids):
            raise ValueError('Known match UIDs must be a collection of nonempty strings')
        known = set(known_match_uids)
        actual = {record['uid'] for record in records if isinstance(record.get('uid'), str) and record['uid']}
        missing_identity = sum(not isinstance(record.get('uid'), str) or not record['uid'] for record in records)
        reason = ('unidentified_records' if missing_identity else
                  'invalid_applied_filters' if applied.get('status') == 'invalid_filters' else
                  'invalid_expected_filters' if expected.get('status') == 'invalid_filters' else
                  'no_known_matches' if not known else None)
        recall = {'value': len(known & actual) / len(known) if reason is None else None,
                  'known': len(known), 'found': len(known & actual), 'reason': reason,
                  'missing_uids': sorted(known - actual), 'unidentified_records': missing_identity}
    return {'scope': scope, 'applied': applied, 'expected': expected,
            'filter_changes': changes, 'known_match_recall': recall}
