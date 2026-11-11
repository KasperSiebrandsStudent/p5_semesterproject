"""Resolve and verify an explicit live release, without VOD fallback."""
import json
from pathlib import Path
import re
import tempfile

from data.live_store import LiveStore
from data.minio_store import sha256
from retrieval.build_live_index import load_indexes

RUN = re.compile(r'\d{8}T\d{6}Z-[a-f0-9]{12}')


def load_current(store=None, cache_root=None, release_id=None):
    store = store or LiveStore()
    cache_root = Path(cache_root or 'data/cache/live')
    cache_root.mkdir(parents=True, exist_ok=True)
    if release_id is not None and not RUN.fullmatch(release_id):
        raise ValueError('Invalid live release ID')
    with tempfile.TemporaryDirectory(dir=cache_root) as temporary:
        temporary = Path(temporary)
        key = f'releases/psm-live/{release_id or "current"}.json'
        store.client.fget_object(store.bucket, key, str(temporary / 'release.json'))
        release = json.loads((temporary / 'release.json').read_text())
        prefix = release.get('index_prefix', '')
        if (release.get('schema_version') != 1 or release.get('kind') != 'psm-live-bm25'
                or not RUN.fullmatch(release.get('release', ''))
                or (release_id is not None and release['release'] != release_id)
                or not re.fullmatch(r'indexes-live/\d{8}T\d{6}Z-[a-f0-9]{12}', prefix)):
            raise ValueError('Invalid live release pointer')
        if release.get('raw_prefix') != 'live-runs/' + release['release']:
            raise ValueError('Invalid live evidence prefix')
        store.client.fget_object(store.bucket, release['raw_prefix'] + '/evidence-manifest.json',
                                 str(temporary / 'evidence.json'))
        if sha256(temporary / 'evidence.json') != release.get('evidence_manifest_sha256'):
            raise ValueError('Live evidence manifest checksum mismatch')
        evidence = json.loads((temporary / 'evidence.json').read_text())
        if evidence.get('source_release') != release.get('source_release'):
            raise ValueError('Live evidence source release mismatch')
        catalogue = store.download_dataset(cache_root / 'datasets', release['dataset'])
        if sha256(catalogue / 'catalogue.jsonl') != release.get('catalogue_sha256'):
            raise ValueError('Live release catalogue checksum mismatch')
        from data.live import read_live_catalogue
        for rows in read_live_catalogue(catalogue / 'catalogue.jsonl').values():
            for row in rows:
                for proof in row['provenance']:
                    if evidence.get('files', {}).get(proof['file']) != proof['sha256']:
                        raise ValueError('Live record evidence binding mismatch')
        providers = sorted(release.get('counts', {}))
        if not providers or any(p not in ('ard', '3cat') for p in providers):
            raise ValueError('Invalid live provider set')
        for file in ['manifest.json', *(p + '.pkl' for p in providers)]:
            store.client.fget_object(store.bucket, prefix + '/' + file, str(temporary / file))
        if sha256(temporary / 'manifest.json') != release.get('index_manifest_sha256'):
            raise ValueError('Live release index manifest checksum mismatch')
        indexes = load_indexes(temporary, catalogue)
        if release['counts'] != {p: len(i.movies) for p, i in indexes.items()}:
            raise ValueError('Live release counts mismatch')
        return catalogue, indexes, release
