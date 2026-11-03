"""
Speed benchmark: the pipeline without and with the decision model.

without: every query goes straight to the search path, with the query as it is
with:    the decision model (DECISION_MODEL in .env) routes the query first,
         so it can go to the search path or the direct answer

Both modes use the same functions as orchestrator.py and the timing in
eval/tracing.py. Each query is run REPEATS times per mode, and the modes are
run after each other for every query so they see the same server load.

Run from the repo root on the school net or VPN:
    python -m eval.benchmark
"""

import json
import statistics
import time
from pathlib import Path

import orchestrator
from data.downloader import download_and_prepare
from eval.tracing import Trace
from models.decision import load_decision_model
from models.llm import start_llm
from models.tool import LLM_ANSWER
from retrieval.bm25 import BM25Search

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

RESULTS_DIR = Path("eval", "results")


def run_without(query, bm25_search, decision_model):
    """Search with the query as it is, no routing."""
    trace = Trace(query)
    orchestrator.handle_search(
        query,
        keywords=query,
        filters={},
        bm25_search=bm25_search,
        decision_model=decision_model,
        trace=trace,
    )
    trace.finish()
    return trace, "search_db"


def run_with(query, bm25_search, decision_model):
    """Route the query with the decision model, then run the chosen tool."""
    trace = Trace(query)
    route = decision_model.route(query, trace)

    if route["tool"] == LLM_ANSWER:
        orchestrator.handle_direct(query, trace)
    else:
        orchestrator.handle_search(
            query,
            keywords=route["query"],
            filters=route.get("filters") or {},
            bm25_search=bm25_search,
            decision_model=decision_model,
            trace=trace,
        )
    trace.finish()
    return trace, route["tool"]


def to_row(mode, query, tool, trace):
    """Pull the numbers we compare out of a finished trace."""
    timing = trace.record["timing"]
    route_seconds = next(
        (s["seconds"] for s in timing["steps"] if s["title"] == "Route query"),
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
    for mode in ("without", "with"):
        mode_rows = [r for r in rows if r["mode"] == mode]
        totals = [r["total_seconds"] for r in mode_rows]
        routes = [r["route_seconds"] for r in mode_rows]
        searches = [r["search_done"] for r in mode_rows if r["search_done"] is not None]
        print(f"\n{mode} decision model ({len(mode_rows)} runs)")
        print(f"  total         mean {statistics.mean(totals):7.3f} s   median {statistics.median(totals):7.3f} s")
        print(f"  routing       mean {statistics.mean(routes):7.3f} s")
        if searches:
            print(f"  search done   mean {statistics.mean(searches):7.3f} s (from start)")

    print("\nper query (mean total, without -> with, tool chosen)")
    for query in QUERIES:
        without = [r["total_seconds"] for r in rows if r["mode"] == "without" and r["query"] == query]
        with_rows = [r for r in rows if r["mode"] == "with" and r["query"] == query]
        tools = sorted({r["tool"] for r in with_rows})
        mean_with = statistics.mean(r["total_seconds"] for r in with_rows)
        print(f"  {query[:36]:<36} {statistics.mean(without):7.3f} -> {mean_with:7.3f} s  {', '.join(tools)}")
    print("-----------------")


def main():
    # same setup as orchestrator.main(), without the chat loop
    download_and_prepare()
    bm25_search = BM25Search()
    decision_model = load_decision_model()
    start_llm()
    orchestrator.warm_up(decision_model)

    # the search plan and hit list are extra work that is not part of the pipeline
    orchestrator.PRINT_SEARCH = False

    rows = []
    for query in QUERIES:
        for repeat in range(REPEATS):
            for mode, run in (("without", run_without), ("with", run_with)):
                print(f"\n=== {mode} | run {repeat + 1}/{REPEATS} | {query}")
                trace, tool = run(query, bm25_search, decision_model)
                rows.append(to_row(mode, query, tool, trace))

    print_summary(rows)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"benchmark_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"(results: {path})")


if __name__ == "__main__":
    main()
