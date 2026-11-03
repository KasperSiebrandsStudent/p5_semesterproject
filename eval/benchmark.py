"""
Speed benchmark: the pipeline without and with the decision model.

without: the pipeline from before the decision model. One gpt-oss call
         (understand) reads the query and either fills the XML search
         fields or answers directly, then BM25 -> fuse -> answer -> checks
with:    the decision model (DECISION_MODEL in .env) routes the query first,
         then the search path or the direct answer in orchestrator.py

Both modes use the same BM25 search, answer and check functions, and the
timing in eval/tracing.py. Each query is run REPEATS times per mode, and the modes are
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
from models.query_builder import build_system_prompt, load_template
from models.tool import LLM_ANSWER, SEARCH_DB
from retrieval.bm25 import (
    BM25Search,
    critique,
    format_for_llm,
    fuse,
    show_summary,
    understand,
    verify,
    write_answer,
)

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

# the old pipeline lets gpt-oss fill the XML template from this prompt
TEMPLATE = load_template()
OLD_SYSTEM_PROMPT = build_system_prompt(TEMPLATE)


def run_without(query, bm25_search, decision_model):
    """The old pipeline: gpt-oss understands the query, no decision model."""
    trace = Trace(query)

    # one LLM call returns either the filled search fields or a direct answer
    filled, direct = understand(query, TEMPLATE, OLD_SYSTEM_PROMPT, trace)

    if direct is not None:
        print(f"\n{direct}")
        trace.mark("llm_answer_done")
        trace.finish()
        return trace, LLM_ANSWER

    trace.step("BM25 database search")
    per_source = bm25_search.search(filled, limit_per_source=orchestrator.BM25_LIMIT_PER_SOURCE)
    trace.mark("database_search_done")

    per_source = decision_model.decide(per_source)
    entries = fuse(per_source, trace)
    context = format_for_llm(entries)

    if entries:
        answer = write_answer(query, context, trace, feedback="")
        trace.mark("llm_answer_done")
        report = verify(answer, entries, trace)
        verdict = critique(answer, context, trace)
        show_summary(report, verdict, entries, trace)

    trace.finish()
    return trace, SEARCH_DB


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

    print("\nper query (mean total and tool chosen, without -> with)")
    for query in QUERIES:
        line = f"  {query[:36]:<36}"
        for mode in ("without", "with"):
            query_rows = [r for r in rows if r["mode"] == mode and r["query"] == query]
            mean_total = statistics.mean(r["total_seconds"] for r in query_rows)
            tools = ", ".join(sorted({r["tool"] for r in query_rows}))
            line += f"  {mode}: {mean_total:7.3f} s ({tools})"
        print(line)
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
