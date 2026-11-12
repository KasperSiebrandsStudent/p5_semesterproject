"""Opt-in full VOD hybrid retrieval, pinned to one verified immutable manifest."""
import argparse
import json
from pathlib import Path
import re
import time

from data.minio_store import sha256
from models.query_builder import matches, run_query
from retrieval.catalogue_search import request_to_filled, InvalidSearch
from retrieval.embedding_contract import Encoder, DIGEST, TEXT_SPEC, digest
from retrieval.fusion import reciprocal_rank_fusion
from retrieval.hybrid_source import validate
from retrieval.qdrant_store import QdrantStore, point_id


def dense_filter(conditions, provider):
    must = [{'key': 'source_psm', 'match': {'value': provider}},
            {'key': 'content_scope', 'match': {'value': 'vod'}}]
    names = {'source': 'source_psm', 'audio_language': 'filter_audio_languages',
             'subtitle_language': 'filter_subtitle_languages', 'category': 'filter_categories'}
    for spec, value in conditions:
        if spec.tag == 'query':
            continue
        if spec.tag in names:
            must.append({'key': names[spec.tag], 'match': {'value': value.casefold()}})
        elif spec.tag in ('max_duration_minutes', 'max_age_rating'):
            number = float(value)
            must.append({'key': 'duration_s' if spec.tag == 'max_duration_minutes' else 'age_min',
                         'range': {'lte': number * 60 if spec.tag == 'max_duration_minutes' else number}})
        else:
            raise InvalidSearch('Unsupported VOD dense filter')
    return {'must': must}


class QdrantHybridSearch:
    def __init__(self, manifest_path, store=None, encoder=None):
        self.path = Path(manifest_path)
        self.manifest = json.loads(self.path.read_text())
        m = self.manifest
        if (m.get('schema_version') != 1 or m.get('kind') != 'psm-qdrant-hybrid'
                or m.get('model_digest') != DIGEST or m.get('text_spec') != TEXT_SPEC
                or m.get('dimension') != 1024 or m.get('distance') != 'Cosine'
                or not re.fullmatch(r'ebu_vod_[A-Za-z0-9_]+', m.get('collection', ''))):
            raise ValueError('Incompatible hybrid manifest')
        if set(m.get('implementation_sha256', {})) != {'build_qdrant_index.py','embedding_contract.py','qdrant_store.py','qdrant_search.py','hybrid_source.py','fusion.py','catalogue_search.py'}:
            raise ValueError('Incomplete hybrid implementation fingerprint')
        for name, expected in m['implementation_sha256'].items():
            if name not in ('build_qdrant_index.py','embedding_contract.py','qdrant_store.py','qdrant_search.py','hybrid_source.py','fusion.py','catalogue_search.py'):
                raise ValueError('Unexpected implementation fingerprint')
            if sha256(Path(__file__).parent/name) != expected:
                raise ValueError('Hybrid implementation fingerprint mismatch')
        for relative, info in m['files'].items():
            path = self.path.parent/relative
            if not relative.startswith('source/') or '..' in Path(relative).parts or path.is_symlink():
                raise ValueError('Invalid hybrid artifact path')
            if path.stat().st_size != info['size'] or sha256(path) != info['sha256']:
                raise ValueError('Hybrid artifact checksum mismatch')
        self.release, self.rows, self.indexes = validate(self.path.parent/'source', m['source_release'])
        if self.release['catalogue_sha256'] != m['catalogue_sha256'] or self.release['counts'] != m['counts']:
            raise ValueError('Hybrid source mismatch')
        self.by_uid = {r['uid']: r for rows in self.rows.values() for r in rows}
        self.store, self.encoder = store or QdrantStore(), encoder or Encoder()
        info = self.store.request('GET', f'/collections/{m["collection"]}')
        config = info['config']['params']['vectors']
        if (info['status'] != 'green' or info['points_count'] != len(self.by_uid)
                or config['size'] != 1024 or config['distance'] != 'Cosine'):
            raise ValueError('Hybrid collection not ready or incompatible')
        self.last_query = None

    def search(self, filled, limit_per_source=5):
        # Validate and rebuild modes using the same strict boundary as CatalogueSearch.
        request = {'query': '', 'filters': {}}
        seen = set()
        for spec, value in filled:
            if spec.tag in seen:
                raise InvalidSearch('Duplicate search field')
            seen.add(spec.tag)
            if spec.tag == 'query':
                request['query'] = value
            else:
                request['filters'][spec.tag] = float(value) if spec.tag in ('max_duration_minutes','max_age_rating') else value
        return self.search_request(request, limit_per_source)

    def search_request(self, request, limit_per_source=5):
        conditions = request_to_filled(request)
        if request.get('filters', {}).get('content_scope', 'vod') != 'vod' or 'live_kind' in request.get('filters', {}):
            raise InvalidSearch('This hybrid backend is VOD only')
        conditions = [(s,v) for s,v in conditions if s.tag != 'content_scope']
        if type(limit_per_source) is not int or not 1 <= limit_per_source <= 100:
            raise InvalidSearch('limit_per_source must be 1..100')
        query = request.get('query', '').strip()
        if len(query) > 10000:
            raise InvalidSearch('Query too long')
        started = time.monotonic()
        components = {'query_embedding':None, 'bm25_search':0.0, 'qdrant_search':None,
                      'dense_result_validation':None, 'hybrid_rank_fusion':None}
        measured = time.monotonic()
        vector = self.encoder.encode([query])[0] if query else None
        if query:
            components['query_embedding'] = time.monotonic()-measured
            components.update(qdrant_search=0.0, dense_result_validation=0.0, hybrid_rank_fusion=0.0)
        limit = max(50, limit_per_source)
        output = {}
        for provider, index in self.indexes.items():
            measured = time.monotonic()
            lexical = run_query(index, conditions, limit=limit)
            components['bm25_search'] += time.monotonic()-measured
            dense = []
            if vector is not None:
                measured = time.monotonic()
                result = self.store.request('POST', f'/collections/{self.manifest["collection"]}/points/query', {
                    'query': vector, 'filter': dense_filter(conditions, provider),
                    'limit': limit, 'with_payload': True, 'params': {'exact': True}})['points']
                components['qdrant_search'] += time.monotonic()-measured
                measured = time.monotonic()
                for point in result:
                    p = point['payload']
                    row = self.by_uid.get(p.get('uid'))
                    if (row is None or point['id'] != point_id(row) or p.get('source_release') != self.release['release']
                            or p.get('model_digest') != DIGEST or row['source_psm'] != provider
                            or not all(matches(row, spec, value) for spec,value in conditions)):
                        raise ValueError('Dense result violates pinned source or filters')
                    dense.append((point['score'], row))
                components['dense_result_validation'] += time.monotonic()-measured
            measured = time.monotonic()
            output[provider] = reciprocal_rank_fusion(lexical, dense, limit=limit_per_source) if vector else lexical[:limit_per_source]
            if vector is not None:
                components['hybrid_rank_fusion'] += time.monotonic()-measured
        self.last_query = {'components_seconds':{k:round(v,6) if v is not None else None for k,v in components.items()},
                           'retrieval_mode': 'qdrant-hybrid' if vector else 'bm25-filter-only',
                           'source_release': self.release['release'], 'collection': self.manifest['collection'],
                           'elapsed_seconds': round(time.monotonic()-started, 4)}
        return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--request', required=True, help='Strict JSON request')
    args = parser.parse_args()
    search = QdrantHybridSearch(args.manifest)
    results = search.search_request(json.loads(args.request))
    from retrieval.catalogue_search import format_results
    print(format_results(results))
    print(json.dumps(search.last_query))


if __name__ == '__main__':
    main()
