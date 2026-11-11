"""Structured search boundary for Jonas' router. No NLP or model prompts here."""
from datetime import datetime, timezone
import json
import math
import os
from xml.etree.ElementTree import Element

from data.live import state_at
from models.query_builder import run_query
from retrieval.fusion import reciprocal_rank_fusion

FIELDS = {
    'query': ('search', 'description'), 'source': ('equals', 'source_psm'),
    'content_scope': ('equals', 'content_scope'), 'live_kind': ('equals', 'live_kind'),
    'max_duration_minutes': ('max_minutes', 'duration_s'), 'audio_language': ('list_contains', 'audio_languages'),
    'subtitle_language': ('list_contains', 'subtitle_languages'), 'category': ('list_contains', 'categories'),
    'max_age_rating': ('max', 'age_min'),
}


class InvalidSearch(ValueError):
    """Caller should ask its user for clarification, rather than drop a condition."""


def request_to_filled(request):
    if (not isinstance(request, dict) or set(request) - {'query', 'filters'}
            or not isinstance(request.get('query', ''), str) or not isinstance(request.get('filters', {}), dict)):
        raise InvalidSearch('Expected {query: string, filters: object}')
    values = dict(request.get('filters', {}))
    if set(values) - (set(FIELDS) - {'query'}):
        raise InvalidSearch('Unsupported filter; conditions cannot be silently discarded')
    values['query'] = request.get('query', '')
    for key, value in values.items():
        if key in ('max_duration_minutes', 'max_age_rating'):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise InvalidSearch(f'Expected a JSON number for {key}')
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise InvalidSearch(f'Invalid numeric filter: {key}') from None
            if isinstance(value, bool) or not math.isfinite(number) or number < 0 or (key == 'max_age_rating' and number > 18):
                raise InvalidSearch(f'Invalid numeric filter: {key}')
        elif not isinstance(value, str) or (not value.strip() and key != 'query'):
            raise InvalidSearch(f'Expected a nonempty string for {key}')
    if 'source' in values and values['source'] not in ('ard', '3cat'):
        raise InvalidSearch('source must be ard or 3cat')
    scope = values.get('content_scope', 'vod')
    if scope not in ('vod', 'live', 'all'):
        raise InvalidSearch('content_scope must be vod, live or all')
    if 'live_kind' in values and (scope != 'live' or values['live_kind'] not in ('channel', 'event')):
        raise InvalidSearch('live_kind requires scope=live and channel or event')
    for key in ('audio_language', 'subtitle_language'):
        if key in values:
            import re
            if (not re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*', values[key])
                    or values[key] in ('und', 'mul', 'zxx', 'ov')):
                raise InvalidSearch('Expected an explicit declared language code')
    return [(Element(key, mode=FIELDS[key][0], field=FIELDS[key][1]), str(value)) for key, value in values.items()]


class CatalogueSearch:
    def __init__(self, vod=None, live_indexes=None, live_release=None, *, enable_live=False,
                 store=None, cache_root=None, clock=None, stale_hours=36, vod_backend=None):
        self.vod = vod
        self.vod_backend = vod_backend or os.getenv("VOD_RETRIEVAL_BACKEND", "bm25")
        if self.vod_backend not in ("bm25", "qdrant-hybrid"):
            raise InvalidSearch("Unknown VOD retrieval backend")
        self.live_indexes = live_indexes
        self.live_release = live_release
        self.enable_live = enable_live
        self.store, self.cache_root = store, cache_root
        self.clock = clock or (lambda: datetime.now(timezone.utc).isoformat())
        self.stale_hours = stale_hours
        self.releases = {}

    def search_request(self, request, limit_per_source=5):
        return self.search(request_to_filled(request), limit_per_source)

    def search(self, filled, limit_per_source=5):
        request, values = {'query': '', 'filters': {}}, {}
        for spec, value in filled:
            if spec.tag not in FIELDS or spec.tag in values:
                raise InvalidSearch('Unsupported or duplicate search field')
            values[spec.tag] = value
            if spec.tag == 'query':
                request['query'] = value
            else:
                if spec.tag in ('max_duration_minutes', 'max_age_rating'):
                    try:
                        value = float(value)
                    except (TypeError, ValueError):
                        raise InvalidSearch('Invalid numeric XML field') from None
                request['filters'][spec.tag] = value
        # Derive field specifications here, never trust caller-supplied modes/paths.
        checked = request_to_filled(request)
        if not isinstance(limit_per_source, int) or isinstance(limit_per_source, bool) or limit_per_source < 1:
            raise InvalidSearch('limit_per_source must be a positive integer')
        scope = values.get('content_scope', 'vod')
        conditions = [(s, v) for s, v in checked if s.tag not in ('content_scope', 'live_kind')]
        branches = []
        if scope in ('vod', 'all'):
            if self.vod is None:
                if self.vod_backend == 'qdrant-hybrid':
                    from retrieval.qdrant_search import QdrantHybridSearch
                    manifest = os.getenv('QDRANT_HYBRID_MANIFEST')
                    if manifest:
                        self.vod = QdrantHybridSearch(manifest)
                    else:
                        from retrieval.hybrid_release import load_current
                        self.vod = load_current(self.store, self.cache_root)
                else:
                    from retrieval.bm25 import BM25Search
                    self.vod = BM25Search(dense=False)
            branches.append(self.vod.search(conditions, limit_per_source))
            self.releases['vod'] = getattr(self.vod, 'release', None)
        if scope in ('live', 'all'):
            if not self.enable_live:
                raise InvalidSearch('Live search is not enabled; no VOD fallback')
            if self.live_indexes is None:
                from retrieval.live_release import load_current
                _, self.live_indexes, self.live_release = load_current(self.store, self.cache_root)
            if 'source' in values and values['source'] not in self.live_indexes:
                raise InvalidSearch('Live provider not included in this release')
            self.releases['live'] = self.live_release
            now = self.clock()
            live_conditions = [(s, v) for s, v in checked if s.tag != 'content_scope']
            hits = {}
            for provider, index in self.live_indexes.items():
                ranked = run_query(index, live_conditions, limit=len(index.movies))
                evaluated = [(score, state_at(r, now, self.stale_hours)) for score, r in ranked]
                hits[provider] = [(score, r) for score, r in evaluated if r['recommendation_eligible']][:limit_per_source]
            branches.append(hits)
        providers = sorted({p for branch in branches for p in branch})
        return {p: reciprocal_rank_fusion(*(branch.get(p, []) for branch in branches), limit=limit_per_source)
                if len(branches) > 1 else branches[0].get(p, []) for p in providers}


def format_results(results):
    """Safe context for answer generation: no stream URLs, tokens or raw source text."""
    allowed = ('uid', 'title', 'description', 'source_psm', 'content_scope', 'live_kind',
               'service_name', 'categories', 'audio_languages', 'subtitle_languages', 'age_min',
               'duration_s', 'scheduled_start', 'scheduled_end', 'temporal_status',
               'status_evaluated_at', 'freshness_status', 'retrieved_at', 'programme_url', 'playback_tested')
    return '\n'.join(json.dumps({k: row.get(k) for k in allowed}, ensure_ascii=False)
                     for hits in results.values() for _, row in hits)
