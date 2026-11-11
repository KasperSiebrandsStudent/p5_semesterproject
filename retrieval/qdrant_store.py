"""Small explicit REST boundary for the isolated Qdrant pilot (no SDK dependency)."""
import json
import math
import os
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from uuid import NAMESPACE_URL, uuid5


def point_id(record):
    if record.get('content_scope') != 'vod' or record.get('source_psm') not in ('ard', '3cat'):
        raise ValueError('Pilot requires an identified VOD record')
    uid = record.get('uid') or record.get('id')
    if not isinstance(uid, str) or not uid:
        raise ValueError('Missing stable identity')
    return str(uuid5(NAMESPACE_URL, f'ebu:vod:{record["source_psm"]}:{uid}'))


def validate_vectors(vectors, count, dimension=None):
    if not isinstance(vectors, list) or len(vectors) != count or not count:
        raise ValueError('Wrong embedding count')
    dimension = dimension or len(vectors[0])
    if not dimension:
        raise ValueError('Empty embedding')
    for vector in vectors:
        if (len(vector) != dimension or any(type(v) not in (float, int) or not math.isfinite(v) for v in vector)
                or sum(v*v for v in vector) == 0):
            raise ValueError('Invalid embedding')
    return dimension


class QdrantStore:
    def __init__(self, url=None, key_file=None):
        self.url = (url or os.environ.get('QDRANT_URL', 'http://127.0.0.1:6333')).rstrip('/')
        parsed = urlparse(self.url)
        if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1')):
            raise ValueError('Use loopback HTTP or HTTPS for authenticated access')
        self.key = Path(key_file or os.environ['QDRANT_API_KEY_FILE']).read_text().strip()
        if not self.key:
            raise ValueError('Empty Qdrant key')

    def request(self, method, path, body=None):
        data = json.dumps(body, allow_nan=False).encode() if body is not None else None
        request = Request(self.url + path, data=data, method=method,
                          headers={'api-key': self.key, 'Content-Type': 'application/json'})
        with urlopen(request, timeout=60) as response:
            result = json.load(response)
        if 'status' in result and result['status'] != 'ok':
            raise RuntimeError('Qdrant operation failed')
        return result.get('result', result)
