"""The chat page. Questions run through the orchestrator graph (ui/pipeline.py).

    python -m ui.server            # needs the models on the cluster (VPN)
    python -m ui.server --demo     # replays recorded runs, no cluster needed
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from models.response_language import LANGUAGES, COUNTRY_LANGUAGES
from orchestrator.state import MAX_HISTORY_SUMMARY_CHARS, MAX_SEARCH_DETAILS_CHARS as DETAILS_LIMIT, RECENT_CHAT_TURNS

HISTORY_WINDOW = RECENT_CHAT_TURNS + 1
MAX_QUESTION_BYTES = max(65536, 1024 + 6 * (1500 + MAX_HISTORY_SUMMARY_CHARS + HISTORY_WINDOW * (4500 + DETAILS_LIMIT)))

STATIC = Path(__file__).parent / 'static'
FILES = {'/': ('index.html', 'text/html'),
         '/i18n.js': ('i18n.js', 'text/javascript'),
         '/app.js': ('app.js', 'text/javascript'), '/language.js': ('language.js', 'text/javascript'), '/dashboard.js': ('dashboard.js', 'text/javascript'),
         '/execution.js': ('execution.js', 'text/javascript'), '/flowchart.js': ('flowchart.js', 'text/javascript'),
         '/tour.js': ('tour.js', 'text/javascript'),
         '/style.css': ('style.css', 'text/css'),
         '/dashboard.css': ('dashboard.css', 'text/css'),
         # grading benchmark answers by hand (eval/benchmark/grading.py)
         '/grade': ('grade.html', 'text/html'), '/grade.js': ('grade.js', 'text/javascript'),
         '/grade.css': ('grade.css', 'text/css'),
         '/brand/echo.svg': ('brand/echo.svg', 'image/svg+xml'),
         '/brand/echo-inverse.svg': ('brand/echo-inverse.svg', 'image/svg+xml'),
         '/brand/Poppins-Regular.woff2': ('brand/Poppins-Regular.woff2', 'font/woff2'),
         '/brand/Poppins-SemiBold.woff2': ('brand/Poppins-SemiBold.woff2', 'font/woff2')}
POLICY = ("default-src 'self'; connect-src 'self' https://ipwho.is; img-src 'self' data: https://upload.wikimedia.org; frame-ancestors 'none'; "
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
            return self.send(200, data)
        if path in FILES:
            name, kind = FILES[path]
            charset = '' if kind.startswith('font') else '; charset=utf-8'
            return self.send(200, (STATIC / name).read_bytes(), kind + charset)
        if path.startswith('/api/grading'):
            return self.grading_get(path, parse_qs(urlsplit(self.path).query))
        if path == '/api/router':
            from eval.router_reports import router_reports

            return self.send(200, {'reports': router_reports()})
        if path == '/api/response-languages':
            return self.send(200, {'languages': LANGUAGES, 'country_languages': COUNTRY_LANGUAGES})
        if path == '/api/status':
            from ui.demo import EXAMPLES

            return self.send(200, {'demo': self.server.demo, 'examples': EXAMPLES if self.server.demo else []})
        if path == '/api/executions':
            from eval.executions import dashboard
            from eval.dashboard import dashboard_data

            data = dashboard() if not self.server.demo else {"total": 0, "recent": [], "recording": True}
            data["evaluations"] = [] if self.server.demo else dashboard_data()["evaluations"]
            return self.send(200, data)
        if path.startswith('/api/executions/'):
            from eval.executions import load_execution

            identifier = path.rsplit('/', 1)[-1]
            execution = self.server.jobs.execution(identifier)
            if execution is None and not self.server.demo:
                execution = load_execution(identifier)
            return self.send(200, execution) if execution else self.send(404, {'error': 'Execution unavailable.'})
        if path.startswith('/api/jobs/'):
            state = self.server.jobs.get(path.rsplit('/', 1)[-1])
            return self.send(200, state) if state else self.send(404, {'error': 'Unknown question'})
        self.send(404, {'error': 'Page not found'})

    def grading_get(self, path, query):
        """The grading page's data: the benchmark runs, one grader's answers, the summary."""
        from eval.benchmark import grading

        def one(name):
            return (query.get(name) or [''])[0]
        try:
            if path == '/api/grading':
                files = []
                for result in grading.result_files():
                    try:
                        runs = len(json.loads(result.read_text(encoding='utf-8')).get('runs') or [])
                    except (OSError, ValueError):
                        continue
                    files.append({'name': result.name, 'runs': runs})
                return self.send(200, {'files': files})
            result = grading.result_path(one('file'))
            if path == '/api/grading/items':
                return self.send(200, grading.items(result, grading.grader_name(one('grader'))))
            if path == '/api/grading/summary':
                return self.send(200, dict(grading.summarize(result), criteria=grading.CRITERIA))
        except ValueError as error:
            return self.send(400, {'error': str(error)})
        return self.send(404, {'error': 'Page not found'})

    def do_POST(self):
        if self.path not in ('/api/questions', '/api/evaluation/save', '/api/grading/save'):
            return self.send(404, {'error': 'Unknown action'})
        # only this page may send questions
        origin = self.headers.get('Origin')
        if origin and origin != 'http://' + self.headers.get('Host', ''):
            return self.send(403, {'error': 'Questions must come from this page'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            limit = MAX_QUESTION_BYTES if self.path == '/api/questions' else 65536
            if not 0 < length <= limit:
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
            history = payload.get('history', [])
            if not isinstance(history, list) or len(history) > HISTORY_WINDOW or any(
                not isinstance(turn, list) or len(turn) not in (2, 3)
                or not isinstance(turn[0], str) or len(turn[0]) > 1500
                or not isinstance(turn[1], str) or len(turn[1]) > 3000
                # the search details of that answer (ui/pipeline.py search_details)
                or (len(turn) == 3 and not (turn[2] is None or isinstance(turn[2], str) and len(turn[2]) <= DETAILS_LIMIT))
                for turn in history
            ):
                return self.send(400, {'error': 'Invalid conversation history.'})
            history_summary = payload.get('history_summary', '')
            if not isinstance(history_summary, str) or len(history_summary) > MAX_HISTORY_SUMMARY_CHARS:
                return self.send(400, {'error': 'Invalid conversation summary.'})
            viewer_country = payload.get('viewer_country')
            if viewer_country is not None and (not isinstance(viewer_country, str) or not re.fullmatch(r'[A-Z]{2}', viewer_country)):
                return self.send(400, {'error': 'Select a country using its two-letter code.'})
            response_language = payload.get('response_language')
            if response_language is not None and (not isinstance(response_language, str) or response_language not in LANGUAGES):
                return self.send(400, {'error': 'Select a supported reply language.'})
            identifier = (
                self.server.jobs.start(question.strip())
                if self.server.demo else self.server.jobs.start(
                    question.strip(), history=history, history_summary=history_summary, viewer_country=viewer_country,
                    response_language=response_language,
                )
            )
            if identifier is None:
                return self.send(409, {'error': 'Another question is running. Please wait.'})
            return self.send(202, {'id': identifier, 'history_window': 0 if self.server.demo else HISTORY_WINDOW})
        if self.path == '/api/grading/save':
            from eval.benchmark import grading
            try:
                result = grading.result_path(payload.get('file'))
                saved = grading.save_grade(result, grading.grader_name(payload.get('grader')),
                                           payload.get('key'), payload.get('grade'))
            except ValueError as error:
                return self.send(400, {'error': str(error)})
            return self.send(200, saved)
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
    print(f'Chat on http://{args.host}:{args.port}  (grade benchmark answers on /grade)', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
