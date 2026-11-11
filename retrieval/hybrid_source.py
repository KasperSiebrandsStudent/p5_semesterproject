"""Materialize one explicitly pinned, approved VOD release; no current lookup."""
import json
from pathlib import Path
import re
import shutil

from data.minio_store import sha256
from data.psm import read_catalogue
from retrieval.build_index import load_indexes, verify


def release_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{8}T\d{6}Z-[a-f0-9]{12}', value):
        raise ValueError('Invalid source release ID')
    return value


def validate(root, expected):
    root = Path(root)
    release_id(expected)
    release = json.loads((root/'release.json').read_text())
    report = json.loads((root/'source-report.json').read_text())
    if (report.get('status') != 'passed' or report.get('activated') is not True
            or report.get('run') != expected or report.get('release') != release
            or release.get('release') != expected or release.get('mode') != 'bm25'
            or release.get('schema_version') != 1):
        raise ValueError('Not an approved matching source release')
    manifest = json.loads((root/'dataset/manifest.json').read_text())
    if (manifest.get('dataset') != release.get('dataset') or manifest.get('catalog_format') != 'psm-jsonl'
            or set(manifest.get('files', {})) != {'catalogue.jsonl', 'schema.json'}):
        raise ValueError('Invalid catalogue manifest')
    for name, info in manifest['files'].items():
        path = root/'dataset'/name
        if sha256(path) != info['sha256'] or path.stat().st_size != info['size']:
            raise ValueError('Source dataset checksum mismatch')
    if sha256(root/'dataset/catalogue.jsonl') != release['catalogue_sha256']:
        raise ValueError('Source release catalogue mismatch')
    if sha256(root/'indexes/manifest.json') != release['index_manifest_sha256']:
        raise ValueError('Source release BM25 manifest mismatch')
    rows = read_catalogue(root/'dataset/catalogue.jsonl')
    if {p: len(v) for p, v in rows.items()} != release['counts']:
        raise ValueError('Source release counts mismatch')
    indexes = load_indexes(root/'indexes', release['catalogue_sha256'])
    verify(indexes, rows)
    return release, rows, indexes


def from_local(report_path, output, expected):
    report_path, output = Path(report_path), Path(output)
    report = json.loads(report_path.read_text())
    output.mkdir(parents=True, exist_ok=False)
    (output/'source-report.json').write_text(json.dumps(report))
    (output/'release.json').write_text(json.dumps(report['release']))
    for name in ('dataset', 'indexes'):
        shutil.copytree(report_path.parent/name, output/name)
    return validate(output, expected)


def from_minio(store, output, expected):
    expected = release_id(expected)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    store.client.fget_object(store.bucket, f'releases/psm-daily/{expected}.json', str(output/'release.json'))
    store.client.fget_object(store.bucket, f'refresh-runs/{expected}/report.json', str(output/'source-report.json'))
    release = json.loads((output/'release.json').read_text())
    prefix = release.get('index_prefix', '')
    dataset = release.get('dataset', '')
    if not re.fullmatch(r'indexes/[A-Za-z0-9_-]+', prefix) or dataset != f'psm-3cat-ard-{expected}':
        raise ValueError('Invalid source object paths')
    for directory, names, remote in [('dataset', ('manifest.json', 'schema.json', 'catalogue.jsonl'), f'datasets/{dataset}'),
                                     ('indexes', ('manifest.json', '3cat.pkl', 'ard.pkl'), prefix)]:
        (output/directory).mkdir()
        for name in names:
            store.client.fget_object(store.bucket, f'{remote}/{name}', str(output/directory/name))
    return validate(output, expected)
