"""Verify persistence after external container recreation and test snapshot restore."""
import argparse
import hashlib
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from retrieval.qdrant_pilot import verify
from retrieval.qdrant_store import QdrantStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pilot-output', type=Path, required=True)
    args = parser.parse_args()
    state = json.loads((args.pilot_output/'pilot-state.json').read_text())
    collection = state['collection']
    if not collection.startswith('ebu_vod_pilot_') or not collection.replace('_', '').isalnum():
        raise ValueError('Not a pilot collection')
    store = QdrantStore()
    for attempt in range(20):
        try:
            store.request('GET', '/')
            break
        except OSError:
            if attempt == 19:
                raise
            time.sleep(1)
    persisted = verify(store, collection, state['points'])
    try:
        urlopen(store.url+'/collections', timeout=10)
    except HTTPError as error:
        if error.code not in (401, 403):
            raise
    else:
        raise ValueError('Unauthenticated access unexpectedly accepted')
    snapshot = store.request('POST', f'/collections/{collection}/snapshots?wait=true')['name']
    request = Request(store.url+f'/collections/{collection}/snapshots/{snapshot}', headers={'api-key': store.key})
    with urlopen(request, timeout=60) as response:
        content = response.read()
    (args.pilot_output/'recovery.snapshot').write_bytes(content)
    restored = collection+'_restored'
    store.request('PUT', f'/collections/{restored}/snapshots/recover?wait=true', {
        'location': f'file:///qdrant/snapshots/{collection}/{snapshot}', 'priority': 'snapshot'})
    controls = verify(store, restored, state['points'])
    report = {'status': 'passed', 'collection': collection, 'restored_collection': restored,
              'persistence_controls': len(persisted), 'restore_controls': len(controls),
              'unauthenticated_access_rejected': True, 'snapshot_sha256': hashlib.sha256(content).hexdigest(),
              'snapshot_bytes': len(content), 'backup_in_minio': False, 'activated': False}
    (args.pilot_output/'recovery-report.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == '__main__':
    main()
