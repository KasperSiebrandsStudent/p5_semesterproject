"""Build an immutable full VOD Qdrant candidate with reusable embeddings."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import math
from pathlib import Path
import time
from uuid import uuid4

from data.minio_store import sha256
from retrieval.embedding_contract import Encoder, VectorCache, TEXT_SPEC, MODEL, DIGEST, cache_key, document_text, digest
from retrieval.hybrid_source import from_local, from_minio
from retrieval.qdrant_store import QdrantStore, point_id, validate_vectors

FIELDS = ('id', 'title', 'description', 'source_psm', 'content_scope', 'duration_s', 'age_min',
          'categories', 'audio_languages', 'subtitle_languages', 'retrieved_at', 'availability_status',
          'programme_url', 'playback_tested')


def payload(row, release):
    result = {k: row.get(k) for k in FIELDS}
    result.update(uid=row['uid'], source_release=release, model_digest=DIGEST,
                  vector_cache_key=cache_key(document_text(row)))
    for name in ('categories', 'audio_languages', 'subtitle_languages'):
        result['filter_'+name] = [v.casefold() for v in row.get(name) or []]
    return result


def verify_collection(store, collection, expected, cache):
    seen, offset = set(), None
    while True:
        request = {'limit': 64, 'with_payload': True, 'with_vector': True}
        if offset is not None:
            request['offset'] = offset
        result = store.request('POST', f'/collections/{collection}/points/scroll', request)
        for point in result['points']:
            identifier = point['id']
            if identifier in seen or expected.get(identifier) != point['payload']:
                raise ValueError('Persisted point identity/payload mismatch')
            vector = point['vector']
            validate_vectors([vector], 1, 1024)
            original = cache.get(point['payload']['vector_cache_key'])
            if original is None or any(abs(a-b) > 1e-5 for a,b in zip(vector, original)):
                raise ValueError('Persisted vector mismatch')
            seen.add(identifier)
        offset = result.get('next_page_offset')
        if offset is None:
            break
    if seen != set(expected):
        raise ValueError('Incomplete collection')
    return len(seen)


def build(output, source_release, local_report, cache_path, store=None, encoder=None):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    report = {'status': 'running', 'activated': False, 'source_release': source_release}
    cache = None
    try:
        source, rows, _ = (from_local(local_report, output/'source', source_release) if local_report
                            else from_minio(store, output/'source', source_release))
        records = [row for p in ('3cat','ard') for row in rows[p]]
        encoder = encoder or Encoder()
        encoder.check()
        cache = VectorCache(cache_path)
        qdrant = QdrantStore()
        collection = 'ebu_vod_' + source_release.replace('-', '_') + '_' + uuid4().hex[:8]
        report['collection'] = collection
        qdrant.request('PUT', f'/collections/{collection}', {'vectors': {'size': 1024, 'distance': 'Cosine'}})
        for field in ('uid', 'source_psm', 'content_scope', 'filter_categories', 'filter_audio_languages', 'filter_subtitle_languages'):
            qdrant.request('PUT', f'/collections/{collection}/index?wait=true', {'field_name': field, 'field_schema': 'keyword'})
        for field in ('duration_s', 'age_min'):
            qdrant.request('PUT', f'/collections/{collection}/index?wait=true', {'field_name': field, 'field_schema': 'float'})
        expected, reused, generated = {}, 0, 0
        for start in range(0, len(records), 16):
            batch = records[start:start+16]
            texts = [document_text(row) for row in batch]
            keys = [cache_key(text) for text in texts]
            vectors = [cache.get(key) for key in keys]
            missing = sorted(set(key for key, value in zip(keys, vectors) if value is None))
            if missing:
                by_key = dict(zip(keys, texts))
                new = encoder.encode([by_key[key] for key in missing])
                cache.put_many(list(zip(missing, new)))
                generated += len(missing)
            reused += sum(v is not None for v in vectors)
            points = [{'id': point_id(row), 'vector': cache.get(key), 'payload': payload(row, source_release)}
                      for row, key in zip(batch, keys)]
            expected.update({p['id']: p['payload'] for p in points})
            if len(expected) != start+len(batch):
                raise ValueError('Duplicate scoped identity')
            qdrant.request('PUT', f'/collections/{collection}/points?wait=true', {'points': points})
            report.update(phase='embedding_and_upload', processed=start+len(batch), total=len(records),
                          cache_reused=reused, vectors_generated=generated)
            (output/'report.json').write_text(json.dumps(report, indent=2))
            if start % 256 == 0:
                print(json.dumps(report), flush=True)
        encoder.check()
        report['phase'] = 'verify_all_vectors'
        (output/'report.json').write_text(json.dumps(report))
        verified = verify_collection(qdrant, collection, expected, cache)
        # Wait for optimizer readiness, with an explicit bounded failure.
        for attempt in range(120):
            info = qdrant.request('GET', f'/collections/{collection}')
            if info['status'] == 'green' and info['points_count'] == len(records):
                break
            if attempt == 119:
                raise ValueError('Collection not ready')
            time.sleep(1)
        manifest = {'schema_version': 1, 'kind': 'psm-qdrant-hybrid', 'source_release': source_release,
                    'collection': collection, 'counts': source['counts'], 'catalogue_sha256': source['catalogue_sha256'],
                    'model': MODEL, 'model_digest': DIGEST, 'dimension': 1024, 'distance': 'Cosine',
                    'text_spec': TEXT_SPEC, 'created_at': datetime.now(timezone.utc).isoformat(),
                    'server': qdrant.request('GET', '/'), 'payload_digest': digest(expected),
                    'implementation_sha256': {name: sha256(Path(__file__).parent/name) for name in
                        ('build_qdrant_index.py','embedding_contract.py','qdrant_store.py','qdrant_search.py','hybrid_source.py','fusion.py','catalogue_search.py')},
                    'files': {str(path.relative_to(output)): {'sha256': sha256(path), 'size': path.stat().st_size}
                              for path in (output/'source').rglob('*') if path.is_file()}}
        (output/'manifest.json').write_text(json.dumps(manifest, indent=2))
        report.update(status='passed', phase='candidate_verified', verified_vectors=verified, counts=source['counts'])
        return report
    except BaseException as error:
        report.update(status='failed', error=f'{type(error).__name__}: {error}')
        raise
    finally:
        if cache:
            cache.close()
        (output/'report.json').write_text(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-release', required=True)
    parser.add_argument('--local-source-report', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cache', type=Path, required=True)
    args = parser.parse_args()
    args.cache.parent.mkdir(parents=True, exist_ok=True)
    # Separate invocations cannot corrupt cache or race as publishers on this node.
    with args.cache.with_suffix('.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.local_source_report:
            store = None
        else:
            from data.minio_store import MinioStore
            store = MinioStore()
        print(json.dumps(build(args.output, args.source_release, args.local_source_report, args.cache, store)))


if __name__ == '__main__':
    main()
