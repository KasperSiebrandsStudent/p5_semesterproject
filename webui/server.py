"""Private cluster demo. One question at a time; model calls run in child processes."""
import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4
import re

STATIC = Path(__file__).parent/'static'


class Jobs:
    def __init__(self, deployment, root, timeout=240):
        self.deployment, self.root, self.timeout = Path(deployment), Path(root), timeout
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.Lock()
        self.guard = threading.Lock()
        self.states = {}

    def start(self, question, backend='bm25'):
        if backend not in ('bm25', 'qdrant-hybrid'):
            raise ValueError('Unknown retrieval backend')
        if not self.lock.acquire(blocking=False):
            return None
        identifier = uuid4().hex
        job = self.root/identifier
        try:
            job.mkdir(mode=0o700)
            (job/'request.json').write_text(json.dumps({'question': question, 'backend': backend}))
            with self.guard:
                # Bound in-memory history without deleting stored reports.
                while len(self.states) >= 100:
                    old = next(iter(self.states))
                    self.states.pop(old)
                self.states[identifier] = {'status': 'running', 'started': time.time()}
            threading.Thread(target=self.execute, args=(identifier,), daemon=True).start()
            return identifier
        except Exception:
            self.lock.release()
            raise

    def execute(self, identifier):
        job = self.root/identifier
        error = None
        try:
            # Inherit no MinIO/SSH credentials. The hybrid worker reads its existing read-only key file.
            env = {k: v for k, v in os.environ.items() if k in ('PATH', 'LANG', 'LC_ALL', 'HOME')}
            env['PYTHONPATH'] = str(Path(__file__).resolve().parent.parent)
            with (job/'worker.log').open('w') as log:
                subprocess.run([sys.executable, '-u', '-m', 'webui.worker', str(self.deployment), str(job)],
                               cwd=str(job), env=env, stdout=log, stderr=log,
                               timeout=self.timeout, check=True)
        except subprocess.TimeoutExpired:
            error = f'Modellen nåede ikke at afslutte inden {self.timeout} sekunder. Prøv et mere præcist spørgsmål.'
        except Exception:
            error = 'Spørgsmålet kunne ikke gennemføres. Prøv igen; en teknisk log er gemt på serveren.'
        finally:
            with self.guard:
                self.states[identifier].update(status='error' if error else 'complete', error=error,
                                               finished=time.time())
            self.lock.release()

    def get(self, identifier):
        if not re.fullmatch(r'[0-9a-f]{32}', identifier):
            return None
        with self.guard:
            state = dict(self.states.get(identifier, {}))
        if not state:
            return None
        state['elapsed'] = round(state.get('finished', time.time())-state['started'], 2)
        progress = self.root/identifier/'progress.json'
        if progress.exists():
            state.update(json.loads(progress.read_text()))
            state['phase_elapsed'] = round(max(0, state.get('finished', time.time())-state.get('phase_started', time.time())), 2)
        if state['status'] == 'complete':
            state['result'] = json.loads((self.root/identifier/'result.json').read_text())
        return state


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # Prompts/URLs are not written to a public access log.

    def send(self, code, data, kind='application/json; charset=utf-8'):
        body = json.dumps(data, ensure_ascii=False).encode() if not isinstance(data, bytes) else data
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        files = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
                 '/style.css': ('style.css', 'text/css'),
                 '/brand/ebu-logo-white.svg': ('brand/ebu-logo-white.svg', 'image/svg+xml'),
                 '/brand/Poppins-Regular.woff2': ('brand/Poppins-Regular.woff2', 'font/woff2'),
                 '/brand/Poppins-SemiBold.woff2': ('brand/Poppins-SemiBold.woff2', 'font/woff2'),
                 '/brand/Poppins-Bold.woff2': ('brand/Poppins-Bold.woff2', 'font/woff2'),
                 '/brand/Poppins-OFL.txt': ('brand/Poppins-OFL.txt', 'text/plain')}
        if path in files:
            name, kind = files[path]
            return self.send(200, (STATIC/name).read_bytes(), kind+'; charset=utf-8')
        if path == '/api/status':
            metadata = json.loads((self.server.jobs.deployment/'deployment.json').read_text())
            return self.send(200, {'metadata': {k: metadata[k] for k in ('commit', 'release', 'counts')},
                                   'backends': ['bm25', 'qdrant-hybrid'], 'scope': 'VOD', 'timeout': self.server.jobs.timeout,
                                   'server_time': datetime.now(timezone.utc).isoformat()})
        if path.startswith('/api/jobs/'):
            state = self.server.jobs.get(path.rsplit('/', 1)[-1])
            return self.send(200, state) if state else self.send(404, {'error': 'Ukendt forespørgsel'})
        self.send(404, {'error': 'Siden findes ikke'})

    def do_POST(self):
        if self.path != '/api/questions':
            return self.send(404, {'error': 'Ukendt handling'})
        # Browsers may only submit from this exact origin. No CORS is enabled.
        origin = self.headers.get('Origin')
        if origin and origin != 'http://'+self.headers.get('Host', ''):
            return self.send(403, {'error': 'Forespørgslen skal komme fra denne side'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length < 1 or length > 8192:
                raise ValueError()
            data = json.loads(self.rfile.read(length))
            question = data['question']
            backend = data.get('backend', 'bm25')
            if backend not in ('bm25', 'qdrant-hybrid'):
                raise ValueError()
            if not isinstance(question, str) or not 1 <= len(question.strip()) <= 1500:
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            return self.send(400, {'error': 'Vælg BM25 eller hybrid, og skriv et spørgsmål på højst 1.500 tegn'})
        identifier = self.server.jobs.start(question.strip(), backend)
        if identifier is None:
            return self.send(409, {'error': 'En forespørgsel kører allerede. Vent et øjeblik og prøv igen.'})
        self.send(202, {'id': identifier})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--deployment', type=Path, required=True)
    parser.add_argument('--jobs', type=Path, required=True)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.jobs = Jobs(args.deployment.resolve(), args.jobs.resolve())
    print(f'Catalogue UI listening on http://{args.host}:{args.port}', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
