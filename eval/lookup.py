"""Compare explicit structured claims with the exact retrieved source record.

Claims are supplied by the evaluator. This does not extract facts from prose.
Duration values use seconds. Scalar language claims test list membership;
list-valued language claims compare the listed codes without regard to order.
"""


def check_facts(claims, entries):
    records = {}
    ambiguous = set()
    for entry in entries:
        record = entry['movie']
        uid = record['uid']
        if uid in records and record != records[uid]:
            ambiguous.add(uid)
        records[uid] = record
    results = []
    for claim in claims:
        record = None if claim['uid'] in ambiguous else records.get(claim['uid'])
        field = claim['field']
        actual = record.get(field) if record is not None else None
        unknown = actual is None or actual == '' or actual == []
        if claim['uid'] in ambiguous:
            verdict, reason = 'unknown', 'ambiguous_id'
        elif record is None:
            verdict, reason = 'unknown', 'missing_record'
        elif unknown:
            verdict, reason = 'unknown', 'missing_metadata'
        else:
            if field in ('audio_languages', 'subtitle_languages') and isinstance(claim['value'], list):
                match = set(claim['value']) == set(actual)
            elif isinstance(actual, list) and not isinstance(claim['value'], list):
                match = claim['value'] in actual
            else:
                match = claim['value'] == actual
            verdict = 'supported' if match else 'contradicted'
            reason = 'value_match' if match else 'value_mismatch'
        results.append(dict(claim, actual=actual, verdict=verdict, reason=reason,
                            source_id=record.get('source_id') if record else None))
    return results
