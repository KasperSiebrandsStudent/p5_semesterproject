"""Build, verify and optionally publish CPU-only BM25 indexes for a PSM snapshot."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pickle
import sys
import tempfile
from uuid import uuid4

from data.catalogs import catalog_format, prepare_catalogs
from data.minio_store import MinioStore, dataset_name, sha256
from data.psm import PROVIDERS, read_catalogue
from retrieval.bm25_core import BM25, load_field_config
from models.query_builder import load_template, run_query

ROOT = Path(__file__).resolve().parent.parent
NAMES = {provider: f"{provider}.pkl" for provider in PROVIDERS}


def load_indexes(directory, expected_catalogue_sha256):
    directory = Path(directory)
    manifest = json.loads((directory / 'manifest.json').read_text())
    if (manifest.get('schema_version') != 1 or manifest.get('kind') != 'psm-bm25'
            or manifest.get('catalogue_sha256') != expected_catalogue_sha256
            or manifest.get('python') != list(sys.version_info[:2])
            or set(manifest.get('files', {})) != set(NAMES.values())):
        raise ValueError('Incompatible index manifest')
    expected_code = {name: sha256(ROOT / name) for name in (
        'retrieval/bm25_core.py', 'retrieval/build_index.py', 'models/query_builder.py',
        'config/bm25.yaml', 'config/fusion.yaml', 'retrieval/search_fields_psm.yaml')}
    if manifest.get('code_sha256') != expected_code:
        raise ValueError('Index code version mismatch; build a release with this code first')
    indexes = {}
    for provider, name in NAMES.items():
        path = directory / name
        info = manifest['files'][name]
        if path.stat().st_size != info['size'] or sha256(path) != info['sha256']:
            raise ValueError(f'Index checksum mismatch: {name}')
        # Only manifests and artifacts produced by our own trusted build are accepted.
        with path.open('rb') as stream:
            index = pickle.load(stream)
        if (not isinstance(index, BM25) or len(index.movies) != manifest['counts'][provider]
                or any(movie['source_psm'] != provider for movie in index.movies)):
            raise ValueError(f'Index records mismatch: {provider}')
        indexes[provider] = index
    return indexes


def verify(indexes, records):
    template = load_template(ROOT / 'models/programme_query_template.xml')
    for provider, index in indexes.items():
        if [r['uid'] for r in index.movies] != [r['uid'] for r in records[provider]]:
            raise ValueError(f'Index identities mismatch: {provider}')
        probe = next(r for r in records[provider] if r.get('title'))
        if not index.search(probe['title'], limit=5):
            raise ValueError(f'Title probe failed: {provider}')
        other = next(p for p in PROVIDERS if p != provider)
        if run_query(index, [(template['source'], other)], limit=5):
            raise ValueError(f'Source filter failed: {provider}')
        for field, value in [('max_duration_minutes', '30'), ('audio_language', 'de')]:
            hits = run_query(index, [(template[field], value)], limit=len(index.movies))
            if field == 'max_duration_minutes':
                assert all(r.get('duration_s') is not None and r['duration_s'] <= 1800 for _, r in hits)
            else:
                assert all('de' in r.get('audio_languages', []) for _, r in hits)


def build(output, publish=False, store=None):
    if catalog_format() != 'psm-jsonl':
        raise ValueError('BUILD_INDEX requires CATALOG_FORMAT=psm-jsonl')
    catalogue = prepare_catalogs()
    if not (catalogue / 'schema.json').is_file():
        raise ValueError('PSM schema is required')
    records = read_catalogue(catalogue / 'catalogue.jsonl')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    fields = ROOT / 'retrieval/search_fields_psm.yaml'
    config = load_field_config(fields)
    counts = {provider: len(rows) for provider, rows in records.items()}
    for provider, rows in records.items():
        with (output / NAMES[provider]).open('wb') as stream:
            pickle.dump(BM25(rows, field_config=config), stream)
    manifest = {
        'schema_version': 1, 'kind': 'psm-bm25', 'dataset': dataset_name(),
        'catalogue_sha256': sha256(catalogue / 'catalogue.jsonl'),
        'schema_sha256': sha256(catalogue / 'schema.json'),
        'created_at': datetime.now(timezone.utc).isoformat(),
        'python': list(sys.version_info[:2]), 'git_commit': os.getenv('GIT_COMMIT'),
        'counts': counts, 'field_config': config,
        'code_sha256': {name: sha256(ROOT / name) for name in (
            'retrieval/bm25_core.py', 'retrieval/build_index.py', 'models/query_builder.py',
            'config/bm25.yaml', 'config/fusion.yaml', 'retrieval/search_fields_psm.yaml')},
        'files': {name: {'size': (output / name).stat().st_size, 'sha256': sha256(output / name)}
                  for name in NAMES.values()},
    }
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    verify(load_indexes(output, manifest['catalogue_sha256']), records)
    prefix = None
    if publish:
        store = store or MinioStore()
        release = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid4().hex[:12]
        prefix = f'indexes/{release}'
        for name in [*NAMES.values(), 'manifest.json']:
            store.client.fput_object(store.bucket, f'{prefix}/{name}', str(output / name))
        with tempfile.TemporaryDirectory() as temporary:
            downloaded = Path(temporary)
            for name in [*NAMES.values(), 'manifest.json']:
                store.client.fget_object(store.bucket, f'{prefix}/{name}', str(downloaded / name))
            if sha256(downloaded / 'manifest.json') != sha256(output / 'manifest.json'):
                raise ValueError('Published index manifest mismatch')
            verify(load_indexes(downloaded, manifest['catalogue_sha256']), records)
    report = {'status': 'passed', 'dataset': manifest['dataset'], 'counts': counts,
              'total': sum(counts.values()), 'kind': 'psm-bm25', 'model_calls': 0,
              'published_prefix': prefix, 'reload_verified': True,
              'minio_round_trip_verified': publish}
    (output / 'build-report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New output directory')
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    build(args.output, args.publish)


if __name__ == '__main__':
    main()
