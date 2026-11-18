"""Audit filter compliance separately from routing and search quality."""


def filter_status(record, filters):
    checks = {}
    for field, wanted in filters.items():
        if field == 'source':
            value = record.get('source') or record.get('source_psm')
            match = None if not value else str(value).casefold() == str(wanted).casefold()
        elif field in ('audio_language', 'subtitle_language'):
            key = 'audio_languages' if field == 'audio_language' else 'subtitle_languages'
            value = record.get(key)
            match = None if not value else wanted in value
        elif field == 'max_duration_minutes':
            value = record.get('duration', record.get('duration_s'))
            match = None if value is None else value <= float(wanted) * 60
        else:
            match = None
        checks[field] = 'unknown' if match is None else ('match' if match else 'violation')
    status = 'violation' if 'violation' in checks.values() else ('unknown' if 'unknown' in checks.values() else 'match')
    return {'status': status, 'fields': checks}


def filter_metrics(returned, filters, expected_ids=None):
    rows = [{'id': row.get('source_id') or row['id'], **filter_status(row, filters)} for row in returned]
    counts = {status: sum(row['status'] == status for row in rows) for status in ('match', 'violation', 'unknown')}
    total = len(rows)
    result = {'returned': total, **counts, 'compliance': counts['match'] / total if total else None,
              'violation_rate': counts['violation'] / total if total else None,
              'unknown_rate': counts['unknown'] / total if total else None, 'rows': rows}
    if expected_ids is not None:
        actual = {row['id'] for row in rows}
        expected = set(expected_ids)
        result.update(missing_ids=sorted(expected - actual), unexpected_ids=sorted(actual - expected),
                      recall=len(expected & actual) / len(expected) if expected else None)
    return result


def compare_filters(expected, applied):
    return {'missing_or_changed': {key: value for key, value in expected.items() if applied.get(key) != value},
            'unexpected': {key: value for key, value in applied.items() if key not in expected}}
