"""Live search acceptance checks, independent of Jonas' model routing."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

from data.live import state_at
from retrieval.catalogue_search import CatalogueSearch, InvalidSearch, format_results


def check(indexes, release, as_of):
    search = CatalogueSearch(live_indexes=indexes, live_release=release, enable_live=True, clock=lambda: as_of)
    cases = []
    for provider, index in indexes.items():
        for original in index.movies:
            row = state_at(original, as_of)
            hits = search.search_request({'query': row['title'], 'filters': {
                'source': provider, 'content_scope': 'live', 'live_kind': row['live_kind']}},
                limit_per_source=len(index.movies))
            found = [r for values in hits.values() for _, r in values]
            cases.append(dict(id=row['uid'], passed=(row['uid'] in {r['uid'] for r in found}) == row['recommendation_eligible']
                              and all(r['source_psm'] == provider and r['content_scope'] == 'live'
                                      and r['live_kind'] == row['live_kind'] for r in found)))
        for kind in ('channel', 'event'):
            hits = search.search_request({'filters': {'source': provider, 'content_scope': 'live', 'live_kind': kind}},
                                         limit_per_source=len(index.movies))
            actual = {r['uid'] for values in hits.values() for _, r in values}
            expected = {r['uid'] for r in index.movies if r['live_kind'] == kind and state_at(r, as_of)['recommendation_eligible']}
            cases.append(dict(filter=kind, source=provider, passed=actual == expected))
    rejected = False
    try:
        search.search_request({'filters': {'source': '3', 'content_scope': 'live'}})
    except InvalidSearch:
        rejected = True
    cases.append(dict(filter='invalid_provider_rejected', passed=rejected))
    context = format_results(search.search_request({'filters': {'content_scope': 'live'}}))
    cases.append(dict(filter='safe_context', passed='stream_urls' not in context and 'source_ref' not in context))
    return dict(status='passed' if all(c['passed'] for c in cases) else 'failed', model_calls=0,
                release=release['release'], counts={p: len(i.movies) for p, i in indexes.items()},
                kinds=dict(Counter(r['live_kind'] for i in indexes.values() for r in i.movies)),
                passed=sum(c['passed'] for c in cases), total=len(cases), cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    from retrieval.live_release import load_current
    _, indexes, release = load_current()
    result = check(indexes, release, datetime.now(timezone.utc).isoformat())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k != 'cases'}))
    if result['status'] != 'passed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
