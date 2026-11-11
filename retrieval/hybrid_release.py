"""Publish/resolve a fully tested Qdrant+BM25 bundle; VOD/live pointers are untouched."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import re
import tempfile
import sqlite3
from urllib.request import Request, urlopen
from uuid import uuid4

from data.minio_store import MinioStore, sha256
from retrieval.qdrant_search import QdrantHybridSearch
from retrieval.qdrant_store import QdrantStore


def download(store, pointer, root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    if (pointer.get('schema_version')!=1 or pointer.get('kind')!='psm-qdrant-hybrid-pointer'
            or not re.fullmatch(r'hybrid-runs/[A-Za-z0-9_-]+',pointer.get('prefix',''))):
        raise ValueError('Invalid hybrid pointer')
    path=root/'manifest.json'
    store.client.fget_object(store.bucket,pointer['prefix']+'/manifest.json',str(path))
    if sha256(path)!=pointer['manifest_sha256']: raise ValueError('Hybrid manifest checksum mismatch')
    manifest=json.loads(path.read_text())
    for name,info in manifest['files'].items():
        if not name.startswith('source/') or '..' in Path(name).parts: raise ValueError('Invalid hybrid file path')
        destination=root/name;destination.parent.mkdir(parents=True,exist_ok=True)
        store.client.fget_object(store.bucket,pointer['prefix']+'/'+name,str(destination))
        if sha256(destination)!=info['sha256']: raise ValueError('Hybrid download checksum mismatch')
    return path


def publish(directory, store=None, activate=False, cache_path=None):
    directory=Path(directory);store=store or MinioStore()
    search=QdrantHybridSearch(directory/'manifest.json')
    report=json.loads((directory/'report.json').read_text())
    controls=json.loads((directory/'controls.json').read_text())
    if (report.get('status')!='passed' or controls.get('status')!='passed'
            or controls['source_release']!=search.release['release']
            or controls['collection']!=search.manifest['collection']):
        raise ValueError('Candidate build/acceptance must pass before publication')
    identifier=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:12]
    prefix='hybrid-runs/'+identifier
    # Only references to a complete immutable bundle can be activated.
    for name in [*search.manifest['files'], 'manifest.json','report.json','controls.json']:
        store.client.fput_object(store.bucket,prefix+'/'+name,str(directory/name))
    pointer={'schema_version':1,'kind':'psm-qdrant-hybrid-pointer','release':identifier,
             'source_release':search.release['release'],'prefix':prefix,
             'collection':search.manifest['collection'],'manifest_sha256':sha256(directory/'manifest.json')}
    with tempfile.TemporaryDirectory() as tmp:
        QdrantHybridSearch(download(store,pointer,Path(tmp)))
    # A collection snapshot and its manifest are separate artifacts. Keep both.
    api=search.store
    snapshot=api.request('POST', f'/collections/{search.manifest["collection"]}/snapshots?wait=true')['name']
    if not re.fullmatch(r'[A-Za-z0-9._-]+',snapshot): raise ValueError('Invalid snapshot name')
    snapshot_path=directory/'collection.snapshot'
    request=Request(api.url+f'/collections/{search.manifest["collection"]}/snapshots/{snapshot}',headers={'api-key':api.key})
    with urlopen(request,timeout=180) as response, snapshot_path.open('wb') as target:
        while chunk:=response.read(1024*1024): target.write(chunk)
    snapshot_key=prefix+'/collection.snapshot'
    store.client.fput_object(store.bucket,snapshot_key,str(snapshot_path))
    with tempfile.TemporaryDirectory() as tmp:
        roundtrip=Path(tmp)/'snapshot'
        store.client.fget_object(store.bucket,snapshot_key,str(roundtrip))
        if sha256(roundtrip)!=sha256(snapshot_path): raise ValueError('Snapshot backup mismatch')
    pointer['snapshot']={'key':snapshot_key,'sha256':sha256(snapshot_path),'collection':search.manifest['collection']}
    if cache_path:
        # SQLite's backup API gives a coherent image even if another process reads it.
        backup=directory/'embedding-cache.sqlite'
        with sqlite3.connect(cache_path) as source,sqlite3.connect(backup) as target:
            source.backup(target)
        fingerprint=sha256(backup);key='embedding-cache/'+fingerprint+'.sqlite'
        store.client.fput_object(store.bucket,key,str(backup))
        with tempfile.TemporaryDirectory() as tmp:
            roundtrip=Path(tmp)/'cache.sqlite'
            store.client.fget_object(store.bucket,key,str(roundtrip))
            if sha256(roundtrip)!=fingerprint: raise ValueError('Embedding cache backup mismatch')
        pointer['embedding_cache']={'key':key,'sha256':fingerprint}
    store._put_json(f'releases/psm-hybrid/{identifier}.json',pointer)
    if activate: store._put_json('releases/psm-hybrid/current.json',pointer)
    result={'status':'passed','activated':activate,'hybrid_release':pointer,'minio_round_trip_verified':True}
    (directory/'publication.json').write_text(json.dumps(result,indent=2))
    return result


def load_current(store=None, cache_root=None):
    store=store or MinioStore()
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'pointer.json'
        store.client.fget_object(store.bucket,'releases/psm-hybrid/current.json',str(path))
        pointer=json.loads(path.read_text())
    # Unique download directory prevents concurrent consumers mixing bundles.
    base=Path(cache_root or tempfile.gettempdir())/'p5-hybrid'
    base.mkdir(parents=True,exist_ok=True)
    root=Path(tempfile.mkdtemp(prefix='release-',dir=base))
    return QdrantHybridSearch(download(store,pointer,root))


def rollback(identifier,store=None):
    if not re.fullmatch(r'\d{8}T\d{6}Z-[a-f0-9]{12}',identifier): raise ValueError('Invalid hybrid release')
    store=store or MinioStore()
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'pointer.json'
        store.client.fget_object(store.bucket,f'releases/psm-hybrid/{identifier}.json',str(path))
        pointer=json.loads(path.read_text())
        if pointer.get('release')!=identifier: raise ValueError('Rollback identity mismatch')
        QdrantHybridSearch(download(store,pointer,Path(tmp)/'verify'))
    store._put_json('releases/psm-hybrid/current.json',pointer)
    return {'status':'passed','rollback_release':identifier}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--directory',type=Path);group.add_argument('--rollback-release')
    parser.add_argument('--activate',action='store_true')
    parser.add_argument('--cache',type=Path)
    args=parser.parse_args()
    # One publisher/rollback process on the designated worker.
    with Path('/home/daki/p5-qdrant/publisher.lock').open('w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        print(json.dumps(rollback(args.rollback_release) if args.rollback_release else publish(args.directory,activate=args.activate,cache_path=args.cache)))


if __name__=='__main__': main()
