import json
import pytest
from data.minio_store import MinioStore
from retrieval.build_index import build, load_indexes
from test_minio_integration import ObjectStore


def setup_catalogue(tmp_path, monkeypatch):
    source = tmp_path / 'source'
    source.mkdir()
    records = [{'id': f'{p}:1', 'source_id': '1', 'source_psm': p,
                'title': 'Nature programme', 'description': 'Forest birds',
                'duration_s': 900, 'audio_languages': ['de'],
                'recommendation_eligible': True, 'content_scope': 'vod'} for p in ['3cat', 'ard']]
    (source / 'catalogue.jsonl').write_text('\n'.join(json.dumps(r) for r in records))
    (source / 'schema.json').write_text('{}')
    for k, v in {'CATALOG_DIR': str(source), 'CATALOG_FORMAT': 'psm-jsonl',
                 'DATA_BACKEND': 'local', 'MINIO_DATASET': 'test-build'}.items():
        monkeypatch.setenv(k, v)


def test_build_publish_download_and_reload(tmp_path, monkeypatch):
    setup_catalogue(tmp_path, monkeypatch)
    store = MinioStore.__new__(MinioStore)
    store.bucket = 'ebu'
    store.client = ObjectStore()
    report = build(tmp_path / 'output', publish=True, store=store)
    assert report['total'] == 2
    assert report['minio_round_trip_verified']
    assert list(store.client.objects)[-1].endswith('/manifest.json')


def test_corrupt_index_is_rejected_before_loading(tmp_path, monkeypatch):
    setup_catalogue(tmp_path, monkeypatch)
    output = tmp_path / 'output'
    build(output)
    manifest = json.loads((output / 'manifest.json').read_text())
    (output / 'ard.pkl').write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='checksum'):
        load_indexes(output, manifest['catalogue_sha256'])
