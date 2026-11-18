"""Runs the questions from the chat page through the orchestrator graph.

The models and the indexes are loaded once when the server starts. One
question runs at a time, and the page asks for its state every 400 ms.
"""
import threading
import time
from uuid import uuid4

from config import load_yaml
from eval.dashboard import dashboard_data, save_evaluation
from eval.metrics import evaluate_rankings
from eval.tracing import Trace
from models.decision import load_decision_model
from models.generation import start_llm
from models.query_builder import load_template
from orchestrator.graph import build_graph
from retrieval.bm25 import BM25Search, RRF_K
from retrieval.fusion import reciprocal_rank_fusion, search_mode

# what the flowchart shows from each step of the trace (ui/static/app.js)
SHOWN = ('route', 'results_per_source', 'merged', 'context_length', 'answer', 'cited', 'invalid')


class Jobs:
    def __init__(self):
        start_llm()
        self.retriever = BM25Search()
        self.graph = build_graph(self.retriever, load_decision_model())
        # Live TV: keep the programme guides fresh in the background
        from data.psm.live import GUIDE
        GUIDE.start()
        self.jobs = {}
        self.busy = threading.Lock()
        self.evaluation_runs = {}
        self.evaluation_lock = threading.Lock()

    def evaluation_search(self, query, source=None):
        """Run each retrieval branch for a query so a person can judge relevance."""
        query = str(query or "").strip()
        if not query or len(query) > 500:
            raise ValueError("Enter a query between 1 and 500 characters.")
        if source is not None and not isinstance(source, str):
            raise ValueError("Choose a source from the configured catalogues.")
        available_sources = {name.casefold(): name for name in self.retriever.indexes}
        if source and source.casefold() not in available_sources:
            raise ValueError("Choose a source from the configured catalogues.")
        source = available_sources.get(source.casefold()) if source else None

        top_k = int(load_yaml("eval.yaml").get("dcg_k", 10))
        template = load_template()
        per_source = self.retriever.search_rankings(
            [(template["keywords"], query)],
            limit_per_source=top_k,
            source_constraints=source,
            mode=search_mode(query, {}),
        )
        rankings, documents = {}, {}
        for method in ("bm25", "dense", "rrf"):
            source_rankings = [
                branches[method]
                for branches in per_source.values()
                if branches[method]
            ]
            merged = reciprocal_rank_fusion(
                *source_rankings, k=RRF_K, limit=top_k, query=query,
            ) if source_rankings else []
            rankings[method] = [movie["uid"] for _score, movie in merged]
            for _score, movie in merged:
                documents[movie["uid"]] = {
                    "uid": movie["uid"],
                    "title": movie.get("title") or "Untitled programme",
                    "source": movie.get("source") or "",
                }

        evaluation_id = uuid4().hex
        with self.evaluation_lock:
            self.evaluation_runs[evaluation_id] = {
                "query": query,
                "source": source,
                "rankings": rankings,
                "documents": documents,
            }
            while len(self.evaluation_runs) > 50:
                self.evaluation_runs.pop(next(iter(self.evaluation_runs)))
        return {
            "id": evaluation_id,
            "query": query,
            "source": source,
            "k": top_k,
            "rankings": {
                method: [documents[uid] for uid in ranked_ids]
                for method, ranked_ids in rankings.items()
            },
        }

    def evaluation_save(self, evaluation_id, judgments):
        with self.evaluation_lock:
            run = self.evaluation_runs.get(str(evaluation_id))
        if run is None:
            raise ValueError("That evaluation search expired. Search again before saving.")
        if not run["documents"]:
            raise ValueError("That query found no results to judge.")
        if not isinstance(judgments, dict):
            raise ValueError("Relevance judgments must be an object of programme IDs and grades.")
        expected = set(run["documents"])
        if set(judgments) != expected:
            raise ValueError("Give a relevance grade for every retrieved programme.")
        grades = {}
        for uid, grade in judgments.items():
            if isinstance(grade, bool) or not isinstance(grade, int) or grade not in range(4):
                raise ValueError("Relevance grades must be integers from 0 to 3.")
            grades[uid] = grade

        top_k = int(load_yaml("eval.yaml").get("dcg_k", 10))
        metrics = evaluate_rankings(run["rankings"], grades, k=top_k)
        row = save_evaluation(run["query"], run["source"], run["rankings"], grades, metrics)
        with self.evaluation_lock:
            self.evaluation_runs.pop(str(evaluation_id), None)
        return {"metrics": row["metrics"], "dashboard": dashboard_data()}

    def start(self, question):
        """Start a question in the background, or return None if one is running."""
        if not self.busy.acquire(blocking=False):
            return None
        identifier = uuid4().hex
        self.jobs[identifier] = {'trace': Trace(question), 'state': None, 'error': None, 'started': time.time()}
        threading.Thread(target=self.run, args=(identifier,), daemon=True).start()
        return identifier

    def run(self, identifier):
        job = self.jobs[identifier]
        try:
            job['state'] = self.graph.invoke({'query': job['trace'].record['query'], 'trace': job['trace']})
        except Exception as error:
            print(f'The question failed: {error!r}', flush=True)
            job['error'] = 'The question could not be answered. See the server log.'
        finally:
            job['trace'].finish()
            self.busy.release()

    def get(self, identifier):
        job = self.jobs.get(identifier)
        if job is None:
            return None
        record = job['trace'].record
        state = {'status': 'running', 'elapsed': round(time.time() - job['started'], 2), 'steps': steps(record)}
        if job['error']:
            state.update(status='error', error=job['error'])
        elif record['timing']:
            state.update(status='complete', result=result(job['state'], record))
        elif record.get('streamed_answer'):
            state['result'] = {'answer': record['streamed_answer'], 'programmes': []}
        return state


def steps(record):
    """The trace steps with their time and data. The last one runs until the trace is done."""
    rows = []
    for i, step in enumerate(record['steps']):
        if i + 1 < len(record['steps']):
            seconds = record['steps'][i + 1]['start'] - step['start']
        elif record['timing']:
            seconds = record['timing']['total_seconds'] - step['start']
        else:
            seconds = None
        rows.append({'label': step['title'], 'seconds': None if seconds is None else round(seconds, 2),
                     'data': {key: step['data'][key] for key in SHOWN if key in step['data']}})
    return rows


def result(state, record):
    """The answer and the programmes it cites, for the chat message."""
    cited = (state.get('report') or {}).get('cited', [])
    programmes = []
    for entry in state.get('entries') or []:
        movie = entry['movie']
        if movie['uid'] in cited:
            programmes.append({'uid': movie['uid'], 'title': movie['title'], 'source': movie['uid'].split(':')[0],
                               'description': movie.get('description'), 'duration': movie.get('duration'),
                               'audio_languages': movie.get('audio_languages'),
                               'year': (movie.get('releaseDate') or '')[:4], 'url': movie.get('programme_url'),
                               'age_rating': movie.get('age_rating'),
                               'subtitle_languages': movie.get('subtitle_languages'),
                               'available_until': movie.get('available_until'),
                               'start_time': movie.get('start_time'), 'end_time': movie.get('end_time'),
                               'running_state': movie.get('running_state'),
                               'metadata_missing': movie.get('metadata_missing', [])})
    return {'answer': state.get('answer'), 'programmes': programmes,
            'total_seconds': record['timing']['total_seconds']}
