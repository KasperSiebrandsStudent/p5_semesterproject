"""Compare explicit structured claims with the exact retrieved source record.

Claims are supplied by the evaluator. This does not extract facts from prose.
"""


def check_facts(claims, entries):
    records = {entry['movie']['uid']: entry['movie'] for entry in entries}
    results = []
    for claim in claims:
        record = records.get(claim['uid'])
        field = claim['field']
        actual = record.get(field) if record is not None else None
        unknown = actual is None or actual == '' or actual == []
        if record is None or unknown:
            verdict = 'unknown'
        elif isinstance(actual, list) and not isinstance(claim['value'], list):
            verdict = 'supported' if claim['value'] in actual else 'contradicted'
        else:
            verdict = 'supported' if claim['value'] == actual else 'contradicted'
        results.append(dict(claim, actual=actual, verdict=verdict,
                            source_id=record.get('source_id') if record else None))
    return results
