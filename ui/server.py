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
FILES = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
         '/style.css': ('style.css', 'text/css'),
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
        if self.path != '/api/questions':
            return self.send(404, {'error': 'Unknown action'})
        # only this page may send questions
        origin = self.headers.get('Origin')
        if origin and origin != 'http://' + self.headers.get('Host', ''):
            return self.send(403, {'error': 'Questions must come from this page'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            question = json.loads(self.rfile.read(min(length, 8192)))['question']
            if not isinstance(question, str) or not 0 < len(question.strip()) <= 1500:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return self.send(400, {'error': 'Write a question of 1 to 1500 characters.'})
        identifier = self.server.jobs.start(question.strip())
        if identifier is None:
            return self.send(409, {'error': 'Another question is running. Please wait.'})
        self.send(202, {'id': identifier})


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
