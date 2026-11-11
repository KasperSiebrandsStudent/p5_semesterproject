"""Build and verify live BM25 artifacts. Existing VOD index fingerprints stay intact."""
import json
from pathlib import Path
import pickle
import sys

from data.live import read_live_catalogue
from data.minio_store import sha256
from retrieval.bm25_core import BM25, load_field_config

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ROOT / 'retrieval/search_fields_live.yaml'
CODE = ('retrieval/bm25_core.py', 'retrieval/build_live_index.py', 'data/live.py',
        'models/query_builder.py', 'retrieval/search_fields_live.yaml', 'data/schemas/live_v1.json')


def code_hashes():
    return {file: sha256(ROOT / file) for file in CODE}


def build(catalogue, output):
    catalogue, output = Path(catalogue), Path(output)
    rows = read_live_catalogue(catalogue / 'catalogue.jsonl')
    output.mkdir(parents=True, exist_ok=False)
    for provider, items in rows.items():
        with (output / f'{provider}.pkl').open('wb') as handle:
            pickle.dump(BM25(items, field_config=load_field_config(FIELDS)), handle)
    manifest = dict(schema_version=1, kind='psm-live-bm25', python=list(sys.version_info[:2]),
                    catalogue_sha256=sha256(catalogue / 'catalogue.jsonl'), schema_sha256=sha256(catalogue / 'schema.json'),
                    counts={p: len(v) for p, v in rows.items()}, code_sha256=code_hashes(),
                    files={f'{p}.pkl': {'size': (output / f'{p}.pkl').stat().st_size,
                                       'sha256': sha256(output / f'{p}.pkl')} for p in rows})
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2))
    verify(load_indexes(output, catalogue), rows)
    return manifest


def load_indexes(directory, catalogue):
    directory, catalogue = Path(directory), Path(catalogue)
    rows = read_live_catalogue(catalogue / 'catalogue.jsonl')
    manifest = json.loads((directory / 'manifest.json').read_text())
    if (manifest.get('schema_version') != 1 or manifest.get('kind') != 'psm-live-bm25'
            or manifest.get('python') != list(sys.version_info[:2]) or manifest.get('code_sha256') != code_hashes()
            or manifest.get('catalogue_sha256') != sha256(catalogue / 'catalogue.jsonl')
            or manifest.get('schema_sha256') != sha256(catalogue / 'schema.json')
            or manifest.get('counts') != {p: len(v) for p, v in rows.items()}
            or set(manifest.get('files', {})) != {f'{p}.pkl' for p in rows}):
        raise ValueError('Incompatible live index manifest')
    indexes = {}
    for provider in rows:
        file = f'{provider}.pkl'
        info, path = manifest['files'][file], directory / file
        if path.stat().st_size != info['size'] or sha256(path) != info['sha256']:
            raise ValueError('Live index checksum mismatch')
        # Private project artifacts only, after manifest/code/catalogue checks.
        with path.open('rb') as handle:
            index = pickle.load(handle)
        if not isinstance(index, BM25) or index.movies != rows[provider]:
            raise ValueError('Live index records mismatch')
        indexes[provider] = index
    return indexes


def verify(indexes, rows):
    for provider, index in indexes.items():
        if index.movies != rows[provider]:
            raise ValueError('Live index identity/order mismatch')
        for row in rows[provider]:
            if row['uid'] not in {r['uid'] for _, r in index.search(row['title'], limit=len(index.movies))}:
                raise ValueError('Live title retrieval failed')
