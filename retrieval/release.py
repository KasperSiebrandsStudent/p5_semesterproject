"""Resolve and pin one approved daily catalogue/index release."""
import json
from pathlib import Path
import re
import tempfile

from data.minio_store import MinioStore, sha256, dataset_name
from data.psm import read_catalogue
from retrieval.build_index import load_indexes, verify


def load_current(store=None, cache_root=None):
    store = store or MinioStore()
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary)
        pointer=root/'current.json'
        store.client.fget_object(store.bucket,'releases/psm-daily/current.json',str(pointer))
        release=json.loads(pointer.read_text())
        prefix=release.get('index_prefix','')
        if (release.get('schema_version')!=1 or release.get('mode')!='bm25'
                or not re.fullmatch(r'indexes/[A-Za-z0-9_-]+',prefix)):
            raise ValueError('Invalid daily release pointer')
        name=dataset_name(release['dataset'])
        catalogue=store.download_dataset(cache_root, dataset=name)
        if sha256(catalogue/'catalogue.jsonl')!=release['catalogue_sha256']:
            raise ValueError('Release catalogue checksum mismatch')
        for file in ('manifest.json','3cat.pkl','ard.pkl'):
            store.client.fget_object(store.bucket,f'{prefix}/{file}',str(root/file))
        if sha256(root/'manifest.json')!=release['index_manifest_sha256']:
            raise ValueError('Release index manifest checksum mismatch')
        indexes=load_indexes(root,release['catalogue_sha256'])
        verify(indexes,read_catalogue(catalogue/'catalogue.jsonl'))
        return catalogue,indexes,release


def main():
    catalogue,indexes,release=load_current()
    print(json.dumps({'status':'passed','release':release['release'],
                      'dataset':release['dataset'], 'mode':release['mode'],
                      'counts':{p:len(index.movies) for p,index in indexes.items()},
                      'catalogue_and_indexes_verified':True,'model_calls':0}))


if __name__ == '__main__':
    main()
