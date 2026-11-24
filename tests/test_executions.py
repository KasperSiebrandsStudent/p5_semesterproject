"""Verify that the dashboard and drill-down use the same measured execution."""

import threading

from eval import executions
from eval.tracing import Trace, operation, record_usage
from models.decision import DecisionModel
from models.query_builder import load_template
from orchestrator.graph import build_graph
from retrieval.bm25 import BM25Search
from retrieval.bm25_core import BM25
from ui.pipeline import Jobs


class FixtureDenseIndex:
    model_name = "fixture-encoder"

    def search(self, query, limit):
        with operation("call", "Ollama embeddings", model=self.model_name) as call:
            record_usage(call, {"prompt_eval_count": 10})
        return [(0.8, FILM), (0.3, LONG_FILM)]


FILM = {"uid": "ARD:1", "title": "Test film", "duration": 1200, "description": "A film description."}
LONG_FILM = {"uid": "ARD:2", "title": "Long test film", "duration": 12000}


def run_job(graph, text):
    jobs = Jobs.__new__(Jobs)
    jobs.graph = graph
    jobs.busy = threading.Lock()
    assert jobs.busy.acquire()
    jobs.jobs = {"execution": {
        "trace": Trace(text), "state": None, "error": None, "started": 0,
        "history": [], "history_summary": "",
    }}
    jobs.run("execution")
    return jobs.execution("execution")


def test_cached_input_is_included_in_total_only_once():
    call = {"kind": "call", "step": 0, "status": "complete"}
    record_usage(call, {"prompt_eval_count": 100, "cached_input_tokens": 70, "eval_count": 20})
    metrics = executions.snapshot("query", [], "complete", 1, operations=[call], recorded=True)["metrics"]
    assert metrics["total_tokens"] == 120
    assert metrics["cached_input_tokens"] == 70
    other = {"kind": "call", "step": 0, "status": "complete", "input_tokens": 10}
    metrics = executions.snapshot("query", [], "complete", 1, operations=[call, other], recorded=True)["metrics"]
    assert metrics["total_tokens"] == 130
    assert metrics["cached_input_tokens"] is None


def test_dashboard_and_drilldown_share_real_stage_metrics(monkeypatch, tmp_path):
    monkeypatch.setattr(executions, "DATABASE", tmp_path / "execution.sqlite3")
    router = DecisionModel.__new__(DecisionModel)
    router.finetuned = True
    router.template = load_template()

    def route_model(query):
        with operation("call", "Ollama chat", model="fixture-router") as call:
            record_usage(call, {"prompt_eval_count": 15, "eval_count": 4})
        return "call:search_db{query:film,max_duration_minutes:30}"

    def write_answer(query, context, trace, **kwargs):
        trace.step("Write answer")
        assert "[ARD:1]" in context and "[ARD:2]" not in context
        with operation("call", "Ollama chat", model="fixture-writer") as call:
            record_usage(call, {"prompt_eval_count": 30, "eval_count": 8})
        return "Here is Test film [ARD:1]."

    def semantic(answer, entries, **kwargs):
        kwargs["query_answer"]["score"] = 0.65
        return [{"uid": "ARD:1", "title": "Test film", "score": 0.75, "claim": answer}]

    router._generate = route_model
    monkeypatch.setattr("orchestrator.nodes.write_answer", write_answer)
    monkeypatch.setattr("retrieval.bm25.score_answer", semantic)
    search = BM25Search.__new__(BM25Search)
    search.dense = True
    search.indexes = {"ARD": BM25([FILM, LONG_FILM])}
    search.dense_indexes = {"ARD": FixtureDenseIndex()}
    run = run_job(build_graph(search, router), "Find a film under 30 minutes")

    assert run["status"] == "complete"
    assert run["plan"]["methods"] == ["BM25", "Dense retrieval"]
    assert run["cited"] == ["ARD:1"]
    events = run["operations"]
    dense = next(event for event in events if event["name"] == "Dense retrieval")
    assert dense["candidates"] == 2 and dense["matched"] == 1
    assert dense["results"][0]["description"] == FILM["description"]
    metrics = run["metrics"]
    assert metrics["searches"] == 2
    assert metrics["retrieved"] == metrics["filtered"] == 2
    assert metrics["used"] == metrics["selected"] == 1
    assert metrics["input_tokens"] == 55 and metrics["output_tokens"] == 12
    assert metrics["token_stages"]["Search"] == {"input_tokens": 10}
    assert metrics["token_stages"]["Generate"] == {"input_tokens": 30, "output_tokens": 8}
    assert metrics["similarity"] == {"query_result": [0.8], "answer_result": [0.75], "query_answer": [0.65]}

    stored = executions.load_execution("execution")
    assert stored == run
    aggregate = executions.dashboard()
    assert aggregate["total"] == 1
    assert aggregate["similarity"]["query_result"]["mean"] == 0.8
    assert aggregate["totals"]["total_tokens"] == 67
    assert aggregate["recent"][0]["id"] == "execution"


def test_failed_calls_remain_visible_without_inventing_tokens_or_retries(monkeypatch, tmp_path):
    monkeypatch.setattr(executions, "DATABASE", tmp_path / "execution.sqlite3")

    class FailedGraph:
        def invoke(self, inputs):
            inputs["trace"].step("Route query")
            with operation("call", "Ollama chat", model="fixture"):
                raise ConnectionError("model unavailable")

    run = run_job(FailedGraph(), "Find a programme")
    assert run["status"] == "error"
    assert run["stages"][0]["status"] == "failed"
    assert run["metrics"]["failed"] == 1
    assert run["metrics"]["total_tokens"] is None
    assert run["metrics"]["retries"] is None
    assert run["operations"][0]["error"] == "ConnectionError"
