"""
Speed benchmark: the LLM or the decision model picks the tool.

Both modes run orchestrator.answer_query() with Kasper's structure: the same
router prompt, the same tools in models/tool.py, the same parsing and the same
search and answer steps. The only difference is the model that picks the tool:

llm:            the LLM (gpt-oss) as router
decision_model: the FunctionGemma decision model

This is the same as benchmark mode in the orchestrator chat, only for a fixed
list of queries. Each query is run REPEATS times per mode, and the modes are
run after each other for every query so they see the same server load.

Run from the repo root on the school net or VPN:
    python -m eval.benchmark
"""

import json
import statistics
import time
from pathlib import Path

from data.downloader import download_and_prepare
from models.decision import DecisionModel, load_decision_model
from models.llm import MODEL as LLM_MODEL, start_llm
from models.tool import LLM_ANSWER, SEARCH_DB
from orchestrator.graph import answer_query, build_graph
from orchestrator.main import warm_up
from orchestrator import nodes
from retrieval.bm25 import BM25Search
from config import load_yaml, project_path

QUERIES = [
    "I want to watch a movie about boats",
    "a war drama from after 1990",
    "a thriller with Tom Cruise",
    "funny movies for the whole family",
    "a documentary about nature",
    "hi",
    "who are you?",
    "what can you help me with?",
]

REPEATS = 3

RESULTS_DIR = project_path(load_yaml("eval.yaml")["results_dir"])

# headings printed for each mode
LABELS = {"llm": "LLM", "decision_model": "Decision model"}


def tool_of(trace):
    """search_db if the trace reached the database search, else llm_answer."""
    return SEARCH_DB if "database_search_done" in trace.record["marks"] else LLM_ANSWER


def to_row(mode, query, tool, trace):
    """Pull the numbers we compare out of a finished trace."""
    timing = trace.record["timing"]
    # "Understand intent" is the routing step of the old pipeline
    route_seconds = next(
        (s["seconds"] for s in timing["steps"] if s["title"] in ("Route query", "Understand intent")),
        0.0,
    )
    return {
        "mode": mode,
        "query": query,
        "tool": tool,
        "route_seconds": route_seconds,
        "search_done": timing["marks"].get("database_search_done"),
        "answer_done": timing["marks"].get("llm_answer_done"),
        "total_seconds": timing["total_seconds"],
        "steps": timing["steps"],
    }


def print_summary(rows):
    """Mean and median per mode, and per query."""
    print("\n--- BENCHMARK ---")
    for mode in LABELS:
        mode_rows = [r for r in rows if r["mode"] == mode]
        totals = [r["total_seconds"] for r in mode_rows]
        routes = [r["route_seconds"] for r in mode_rows]
        searches = [r["search_done"] for r in mode_rows if r["search_done"] is not None]
        print(f"\n{LABELS[mode]} ({len(mode_rows)} runs)")
        print(f"  total         mean {statistics.mean(totals):7.3f} s   median {statistics.median(totals):7.3f} s")
        print(f"  routing       mean {statistics.mean(routes):7.3f} s")
        if searches:
            print(f"  search done   mean {statistics.mean(searches):7.3f} s (from start)")

    print("\nper query (mean total and tool chosen, LLM -> Decision model)")
    for query in QUERIES:
        line = f"  {query[:36]:<36}"
        for mode in LABELS:
            query_rows = [r for r in rows if r["mode"] == mode and r["query"] == query]
            mean_total = statistics.mean(r["total_seconds"] for r in query_rows)
            tools = ", ".join(sorted({r["tool"] for r in query_rows}))
            line += f"  {LABELS[mode]}: {mean_total:7.3f} s ({tools})"
        print(line)
    print("-----------------")


def main():
    # same setup as orchestrator.main(), without the chat loop
    download_and_prepare()
    bm25_search = BM25Search()
    decision_model = load_decision_model()
    start_llm()
    warm_up(decision_model)

    # the LLM as router, with the same prompt and tools as the decision model
    benchmark_config = load_yaml("eval.yaml")["benchmark_router"]
    llm_router = DecisionModel(
        model=LLM_MODEL,
        num_predict=benchmark_config["num_predict"],
        think=benchmark_config["think"],
    )
    llm_router.route("hi")
    routers = {"llm": llm_router, "decision_model": decision_model}

    # The search plan and hit list are extra work that is not part of the pipeline.
    nodes.PRINT_SEARCH = False
    decision_graph = build_graph(bm25_search, decision_model)
    llm_graph = build_graph(bm25_search, llm_router)

    rows = []
    for query in QUERIES:
        for repeat in range(REPEATS):
            for mode, router in routers.items():
                print(f"\n=== {LABELS[mode]} | run {repeat + 1}/{REPEATS} | {query}")
                graph = llm_graph if mode == "llm" else decision_graph
                trace = answer_query(graph, query)
                rows.append(to_row(mode, query, tool_of(trace), trace))

    print_summary(rows)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"benchmark_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"(results: {path})")


if __name__ == "__main__":
    main()
