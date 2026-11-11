"""Jenkins entrypoint for full build, direct acceptance, backup and opt-in activation."""
import fcntl
import json
import os
from pathlib import Path
from datetime import datetime,timezone
from uuid import uuid4

from data.minio_store import MinioStore
from retrieval.build_qdrant_index import build
from retrieval.evaluate_qdrant import evaluate
from retrieval.hybrid_release import publish
from retrieval.hybrid_source import release_id
from retrieval.qdrant_search import QdrantHybridSearch
from data.minio_store import sha256
import tempfile
import re


def main():
    root=Path('/home/daki/p5-qdrant')
    source=release_id(os.environ['SOURCE_RELEASE'])
    candidate=os.environ.get('CANDIDATE_DIRECTORY','').strip()
    cache=root/'cache/bge-m3.sqlite'
    cache.parent.mkdir(parents=True,exist_ok=True)
    activate=os.environ.get('ACTIVATE_HYBRID','false').lower()=='true'
    store=MinioStore()
    with (root/'publisher.lock').open('w') as lock,cache.with_suffix('.lock').open('w') as cache_lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        fcntl.flock(cache_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not cache.exists():
            # Recover cache only from our verified hybrid pointer; missing initial pointer is normal.
            from minio.error import S3Error
            with tempfile.TemporaryDirectory(dir=cache.parent) as tmp:
                tmp=Path(tmp)
                try:
                    store.client.fget_object(store.bucket,'releases/psm-hybrid/current.json',str(tmp/'pointer.json'))
                except S3Error as error:
                    if error.code not in ('NoSuchKey','NoSuchObject'): raise
                else:
                    saved=json.loads((tmp/'pointer.json').read_text()).get('embedding_cache')
                    if saved:
                        if not re.fullmatch(r'embedding-cache/[a-f0-9]{64}\.sqlite',saved.get('key','')):
                            raise ValueError('Invalid embedding cache backup reference')
                        store.client.fget_object(store.bucket,saved['key'],str(tmp/'cache.sqlite'))
                        if sha256(tmp/'cache.sqlite')!=saved['sha256']: raise ValueError('Embedding cache backup checksum mismatch')
                        os.replace(tmp/'cache.sqlite',cache)
        directory = None
        try:
            if candidate:
                directory=Path(candidate).resolve()
                if directory.parent != root/'artifacts': raise ValueError('Candidate must be a direct artifact directory')
                search=QdrantHybridSearch(directory/'manifest.json')
                if search.release['release']!=source: raise ValueError('Candidate source release mismatch')
            else:
                directory=root/'artifacts'/('build-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8])
                build(directory,source,None,cache,store)
                search=QdrantHybridSearch(directory/'manifest.json')
            controls=evaluate(search)
            (directory/'controls.json').write_text(json.dumps(controls,ensure_ascii=False,indent=2))
            if controls['status']!='passed': raise ValueError('Hybrid acceptance failed; pointer unchanged')
            result=publish(directory,store,activate,cache)
            print(json.dumps(result))
        finally:
            if directory is not None and directory.is_dir():
                archive=Path(os.environ.get('WORKSPACE','.'))/'artifacts/qdrant'/('build-'+str(os.environ.get('BUILD_NUMBER','manual'))+'-'+uuid4().hex[:8])
                archive.mkdir(parents=True,exist_ok=False)
                for name in ('report.json','controls.json','publication.json','manifest.json'):
                    if (directory/name).is_file():
                        (archive/name).write_bytes((directory/name).read_bytes())



if __name__=='__main__': main()
