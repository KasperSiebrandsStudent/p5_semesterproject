"""Build and validate 10+10 records without changing any active search release."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.request import Request, urlopen
from uuid import uuid4

from data.psm import read_catalogue
from retrieval.qdrant_store import QdrantStore, point_id, validate_vectors

MODEL = 'bge-m3:latest'
EXPECTED_MODEL = '7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab'
EXPECTED_CATALOGUE = '7fb0be9403ac927d56bc3d99979ace25c99145183de5ef57691ead75069b1b48'
SOURCE_RELEASE = '20261111T072642Z-97977bf99546'
TEXT_VERSION = 'vod-title-description-categories-v1'
PAYLOAD_FIELDS = ('id', 'title', 'description', 'source_psm', 'content_scope',
                  'categories', 'audio_languages', 'subtitle_languages', 'duration_s', 'age_min')


def ollama(host, path, body=None):
    request = Request(host.rstrip('/') + path, data=json.dumps(body).encode() if body else None,
                      headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=180) as response:
        return json.load(response)


def check_model(host):
    matches = [m for m in ollama(host, '/api/tags')['models'] if m['name'] == MODEL]
    if len(matches) != 1 or matches[0]['digest'] != EXPECTED_MODEL:
        raise ValueError('Embedding model identity mismatch')


def text_for(record):
    return '\n'.join([record.get('title') or '', record.get('description') or '',
                      ' '.join(record.get('categories') or [])]).strip()


def embed(host, texts):
    # Actual HTTP batches, not a batch_size argument ignored by the encoder.
    vectors = []
    for start in range(0, len(texts), 4):
        vectors.extend(ollama(host, '/api/embed', {'model': MODEL, 'input': texts[start:start+4],
                       'truncate': False, 'keep_alive': '2m', 'options': {'num_thread': 2}})['embeddings'])
    validate_vectors(vectors, len(texts))
    return vectors


def verify(store, collection, points):
    actual, offset = [], None
    while True:
        body = {'limit': 100, 'with_payload': True, 'with_vector': False}
        if offset is not None:
            body['offset'] = offset
        response = store.request('POST', f'/collections/{collection}/points/scroll', body)
        actual.extend(response['points'])
        offset = response.get('next_page_offset')
        if offset is None:
            break
    expected = {p['id']: p['payload'] for p in points}
    if {p['id']: p['payload'] for p in actual} != expected:
        raise ValueError('Persisted IDs/payload mismatch')
    controls = []
    for point in points:
        # Identity filter verifies exact round trip; it is not a relevance test.
        result = store.request('POST', f'/collections/{collection}/points/query', {
            'query': point['vector'], 'limit': 1, 'with_payload': True,
            'filter': {'must': [{'key': 'uid', 'match': {'value': point['payload']['uid']}}]}})['points']
        if len(result) != 1 or result[0]['id'] != point['id'] or result[0]['score'] < .99:
            raise ValueError('Vector identity round trip failed')
        controls.append({'id': point['id'], 'passed': True})
    for source in ('ard', '3cat'):
        result = store.request('POST', f'/collections/{collection}/points/query', {
            'query': points[0]['vector'], 'limit': 20, 'with_payload': True,
            'filter': {'must': [{'key': 'source_psm', 'match': {'value': source}}]}})['points']
        if len(result) != 10 or any(p['payload']['source_psm'] != source for p in result):
            raise ValueError('Source filter failed')
        controls.append({'source': source, 'passed': True})
    return controls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalogue', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--collection')
    parser.add_argument('--ollama-host', default='http://172.24.198.45:11434')
    args = parser.parse_args()
    store = QdrantStore()
    if args.verify_only:
        state = json.loads((args.output / 'pilot-state.json').read_text())
        collection = args.collection or state['collection']
        if not re.fullmatch(r'ebu_vod_pilot_[a-zA-Z0-9_]+', collection):
            raise ValueError('Not a pilot collection')
        controls = verify(store, collection, state['points'])
        print(json.dumps({'status': 'passed', 'collection': collection, 'controls': len(controls)}))
        return
    started = time.monotonic()
    args.output.mkdir(parents=True, exist_ok=False)
    report = {'status': 'failed', 'activated': False, 'source_release': SOURCE_RELEASE}
    try:
        raw = args.catalogue.read_bytes()
        if hashlib.sha256(raw).hexdigest() != EXPECTED_CATALOGUE:
            raise ValueError('Wrong catalogue release/hash')
        sources = read_catalogue(args.catalogue)
        records = [r for source in ('3cat', 'ard') for r in sorted(sources[source], key=lambda r:r['uid'])[:10]]
        if Counter(r['source_psm'] for r in records) != {'ard': 10, '3cat': 10}:
            raise ValueError('Wrong pilot counts')
        check_model(args.ollama_host)
        texts = [text_for(r) for r in records]
        vectors = embed(args.ollama_host, texts)
        dimension = validate_vectors(vectors, 20)
        check_model(args.ollama_host)
        collection = 'ebu_vod_pilot_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid4().hex[:8]
        store.request('PUT', f'/collections/{collection}', {'vectors': {'size': dimension, 'distance': 'Cosine'}})
        for field in ('uid', 'source_psm', 'content_scope'):
            store.request('PUT', f'/collections/{collection}/index?wait=true', {'field_name': field, 'field_schema': 'keyword'})
        points = []
        for record, vector, text in zip(records, vectors, texts):
            payload = {k: record.get(k) for k in PAYLOAD_FIELDS}
            payload.update(uid=record['uid'], source_release=SOURCE_RELEASE, model_digest=EXPECTED_MODEL,
                           text_sha256=hashlib.sha256(text.encode()).hexdigest(), text_version=TEXT_VERSION)
            points.append({'id': point_id(record), 'vector': vector, 'payload': payload})
        for _ in range(2):  # Idempotent upsert must not duplicate points.
            store.request('PUT', f'/collections/{collection}/points?wait=true', {'points': points})
        controls = verify(store, collection, points)
        probes = []
        for query, vector in zip(['nature documentaries', 'naturdokumentarer'], embed(args.ollama_host, ['nature documentaries', 'naturdokumentarer'])):
            result = store.request('POST', f'/collections/{collection}/points/query', {'query': vector, 'limit': 5, 'with_payload': True})['points']
            probes.append({'query': query, 'results': [{'id': p['payload']['uid'], 'title': p['payload']['title'], 'score': p['score']} for p in result]})
        (args.output/'pilot-state.json').write_text(json.dumps({'collection': collection, 'points': points}))
        (args.output/'semantic-probes.json').write_text(json.dumps(probes, ensure_ascii=False, indent=2))
        report.update(status='passed', collection=collection, counts={'ard': 10, '3cat': 10}, dimension=dimension,
                      model=MODEL, model_digest=EXPECTED_MODEL, text_version=TEXT_VERSION,
                      catalogue_sha256=EXPECTED_CATALOGUE, controls_passed=len(controls),
                      semantic_quality_evaluated=False, idempotent_upsert_verified=True,
                      server=store.request('GET', '/'), elapsed_seconds=round(time.monotonic()-started, 2))
        print(json.dumps(report))
    finally:
        (args.output/'report.json').write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
