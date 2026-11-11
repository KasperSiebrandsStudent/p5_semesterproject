"""Versioned BGE-M3 encoding and a persistent content-addressed local cache."""
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from retrieval.qdrant_store import validate_vectors

MODEL = 'bge-m3:latest'
DIGEST = '7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab'
TEXT_SPEC = {'version': 2, 'fields': ['title', 'description', 'categories'],
             'title_chars': 1000, 'description_chars': 8500, 'categories_chars': 500,
             'join': '\n', 'model_truncate': False}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def document_text(row):
    return '\n'.join([(row.get('title') or '')[:1000],
                      (row.get('description') or '')[:8500],
                      ' '.join(row.get('categories') or [])[:500]]).strip()


def cache_key(text):
    return digest({'model': DIGEST, 'text_spec': TEXT_SPEC, 'text': text})


class Encoder:
    def __init__(self, host='http://172.24.198.45:11434'):
        self.host = host.rstrip('/')

    def request(self, path, body=None):
        for attempt in range(3):
            try:
                req = Request(self.host + path, data=canonical(body).encode() if body else None,
                              headers={'Content-Type': 'application/json'})
                with urlopen(req, timeout=180) as response:
                    return json.load(response)
            except (HTTPError, URLError, TimeoutError) as error:
                if isinstance(error, HTTPError) and error.code not in (429, 500, 502, 503, 504):
                    raise
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)

    def check(self):
        models = [m for m in self.request('/api/tags')['models'] if m['name'] == MODEL]
        if len(models) != 1 or models[0]['digest'] != DIGEST:
            raise ValueError('Embedding model digest mismatch; refuse mixed model versions')

    def encode(self, texts):
        if not texts or len(texts) > 16 or any(not isinstance(t, str) or not t for t in texts):
            raise ValueError('Expected 1..16 nonempty texts')
        self.check()
        vectors = self.request('/api/embed', {'model': MODEL, 'input': texts,
            'truncate': False, 'keep_alive': '5m', 'options': {'num_thread': 2}})['embeddings']
        validate_vectors(vectors, len(texts), 1024)
        self.check()
        return vectors


class VectorCache:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, value TEXT, sha TEXT)')

    def get(self, key):
        row = self.db.execute('SELECT value, sha FROM vectors WHERE key=?', (key,)).fetchone()
        if row is None:
            return None
        value = json.loads(row[0])
        if digest(value) != row[1]:
            raise ValueError('Corrupt embedding cache')
        validate_vectors([value], 1, 1024)
        return value

    def put_many(self, entries):
        with self.db:
            self.db.executemany('INSERT OR REPLACE INTO vectors VALUES (?,?,?)',
                                [(key, canonical(value), digest(value)) for key, value in entries])

    def close(self):
        self.db.close()
