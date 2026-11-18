"""The chat page. Questions run through the orchestrator graph (ui/pipeline.py).

    python -m ui.server            # needs the models on the cluster (VPN)
    python -m ui.server --demo     # replays recorded runs, no cluster needed
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import urlsplit

STATIC = Path(__file__).parent / 'static'
FILES = {'/': ('index.html', 'text/html'), '/dashboard': ('dashboard.html', 'text/html'),
         '/app.js': ('app.js', 'text/javascript'), '/dashboard.js': ('dashboard.js', 'text/javascript'),
         '/style.css': ('style.css', 'text/css'),
         '/dashboard.css': ('dashboard.css', 'text/css'),
         '/brand/Poppins-Regular.woff2': ('brand/Poppins-Regular.woff2', 'font/woff2'),
         '/brand/Poppins-SemiBold.woff2': ('brand/Poppins-SemiBold.woff2', 'font/woff2')}
POLICY = ("default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
          "base-uri 'none'; form-action 'self'")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # the questions are not written to the log

    def send(self, code, data, kind='application/json; charset=utf-8'):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', POLICY)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/api/evaluation':
            from eval.dashboard import dashboard_data
            data = dashboard_data()
            retriever = getattr(self.server.jobs, 'retriever', None)
            data['sources'] = list(retriever.indexes) if retriever else []
            return self.send(200, data)
        if path in FILES:
            name, kind = FILES[path]
            charset = '' if kind.startswith('font') else '; charset=utf-8'
            return self.send(200, (STATIC / name).read_bytes(), kind + charset)
        if path == '/api/status':
            return self.send(200, {'demo': self.server.demo})
        if path.startswith('/api/jobs/'):
            state = self.server.jobs.get(path.rsplit('/', 1)[-1])
            return self.send(200, state) if state else self.send(404, {'error': 'Unknown question'})
        self.send(404, {'error': 'Page not found'})

    def do_POST(self):
        if self.path not in ('/api/questions', '/api/evaluation/search', '/api/evaluation/save'):
            return self.send(404, {'error': 'Unknown action'})
        # only this page may send questions
        origin = self.headers.get('Origin')
        if origin and origin != 'http://' + self.headers.get('Host', ''):
            return self.send(403, {'error': 'Questions must come from this page'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 65536:
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            return self.send(400, {'error': 'Request body must be a JSON object.'})
        if self.path == '/api/questions':
            question = payload.get('question')
            if not isinstance(question, str) or not 0 < len(question.strip()) <= 1500:
                return self.send(400, {'error': 'Write a question of 1 to 1500 characters.'})
            identifier = self.server.jobs.start(question.strip())
            if identifier is None:
                return self.send(409, {'error': 'Another question is running. Please wait.'})
            return self.send(202, {'id': identifier})
        if self.path == '/api/evaluation/search':
            query = payload.get('query')
            if not isinstance(query, str):
                return self.send(400, {'error': 'Enter an evaluation query.'})
            if not hasattr(self.server.jobs, 'evaluation_search'):
                return self.send(503, {'error': 'Retrieval evaluation is unavailable in demo mode.'})
            try:
                return self.send(200, self.server.jobs.evaluation_search(query, payload.get('source')))
            except ValueError as error:
                return self.send(400, {'error': str(error)})
            except Exception as error:
                print(f'Retrieval evaluation failed: {error!r}', flush=True)
                return self.send(500, {'error': 'Retrieval evaluation failed. See the server log.'})
        if self.path == '/api/evaluation/save':
            if not hasattr(self.server.jobs, 'evaluation_save'):
                return self.send(503, {'error': 'Retrieval evaluation is unavailable in demo mode.'})
            try:
                saved = self.server.jobs.evaluation_save(payload.get('id'), payload.get('judgments'))
                return self.send(200, saved)
            except ValueError as error:
                return self.send(400, {'error': str(error)})
            except Exception as error:
                print(f'Saving retrieval evaluation failed: {error!r}', flush=True)
                return self.send(500, {'error': 'Could not save the evaluation. See the server log.'})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--demo', action='store_true', help='replay recorded runs instead of calling the models')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()

    if args.demo:
        from ui.demo import DemoJobs
        jobs = DemoJobs()
    else:
        from ui.pipeline import Jobs
        print('Loading the indexes and the models...', flush=True)
        jobs = Jobs()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.demo, server.jobs = args.demo, jobs
    print(f'Chat on http://{args.host}:{args.port}', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
