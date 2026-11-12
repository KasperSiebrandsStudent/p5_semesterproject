"""
Top-level interactive orchestrator for the project.

Pipeline:

    user query
      -> FunctionGemma picks a tool (search_db or llm_answer)
      -> search_db:  per-field BM25 + typed filters -> decide -> fuse -> LLM rewrite -> checks
      -> llm_answer: LLM answers directly, no search

Building blocks:

* :mod:`data.catalogs` - resolve local or MinIO XML catalogues.
* :mod:`retrieval.bm25` - BM25 search and the answer/check helpers.
* :mod:`retrieval.bm25_core` - per-field BM25 index, configured by config/bm25.yaml.
* :mod:`models.decision` - FunctionGemma router and search builder.
* :mod:`models.generation` - LLM answer generation.
"""

import json

from models.decision import DecisionModel, load_decision_model
from models.generation import generate_llm_answer, start_llm
from models.answer_language import with_answer_language, record_answer_language
from models.llm import MODEL as LLM_MODEL, ask_llm
from models.query_builder import matches
from models.tool import LLM_ANSWER
from retrieval.catalogue_search import InvalidSearch
from retrieval.bm25 import (
    BM25Search,
    fuse,
    format_for_llm,
    write_answer,
    verify,
    critique,
    show_summary,
)
from eval.tracing import Trace
from config import load_yaml
from data.catalogs import catalog_format

ORCHESTRATOR_CONFIG = load_yaml("orchestrator.yaml")
BM25_CONFIG = load_yaml("bm25.yaml")


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Set to False to silence the search plan and result printing.
PRINT_SEARCH = ORCHESTRATOR_CONFIG["print_search"]

# System prompt used when the router sends a query to llm_answer.
DIRECT_PROMPT = ORCHESTRATOR_CONFIG.get("psm_direct_prompt", ORCHESTRATOR_CONFIG["direct_prompt"]) if catalog_format() == "psm-jsonl" else ORCHESTRATOR_CONFIG["direct_prompt"]

EXIT_COMMANDS = {"exit", "quit"}


# ---------------------------------------------------------------------------
# Printing helpers
# ---------------------------------------------------------------------------

def split_search(filled):
    """Split (spec, value) pairs into BM25 text and typed filters."""
    text = " ".join(
        value for spec, value in filled
        if spec.get("mode") == "search"
    )

    filters = [
        (spec, value)
        for spec, value in filled
        if spec.get("mode") != "search"
    ]

    return text, filters


def print_search_plan(filled, bm25_search):
    """Print, per source, how the search narrows the rows.

    bm25_fields:          each indexed field, its weight, and rows it matched.
    rows_with_text_match: rows matching the text query in any field.
    filters:              each typed check, and how many rows it keeps on its own.
    rows_after_all:       rows that match the text AND pass every filter.
    """
    text, filters = split_search(filled)

    plan = {
        "text_query": text or None,
        "filters": [
            {
                "field": spec.get("field") or spec.tag,
                "mode": spec.get("mode"),
                "value": value,
            }
            for spec, value in filters
        ],
        "sources": {},
    }

    for name, index in bm25_search.indexes.items():
        rows = index.movies

        info = (
            index.explain(text)
            if text
            else {
                "fields": {},
                "rows_with_any_match": 0,
            }
        )

        text_rows = (
            [movie for _, movie in index.search(text, limit=len(rows))]
            if text
            else rows
        )

        after_all = sum(
            1
            for movie in text_rows
            if all(
                matches(movie, spec, value)
                for spec, value in filters
            )
        )

        filter_counts = [
            {
                "field": spec.get("field") or spec.tag,
                "rows_kept_alone": sum(
                    1
                    for movie in rows
                    if matches(movie, spec, value)
                ),
            }
            for spec, value in filters
        ]

        plan["sources"][name] = {
            "rows": len(rows),
            "bm25_fields": info["fields"],
            "rows_with_text_match": (
                info["rows_with_any_match"]
                if text
                else None
            ),
            "filter_counts": filter_counts,
            "rows_after_all": after_all,
        }

    print("\n--- SEARCH PLAN ---")
    print(json.dumps(plan, indent=2, ensure_ascii=False))


def print_search_results(per_source):
    """Print the top hits from each source as readable JSON."""
    results = {
        source: [
            {
                "rank": rank,
                "uid": movie["uid"],
                "title": movie["title"],
                "year": (movie.get("releaseDate") or "")[:4] or None,
                "score": round(score, 4),
            }
            for rank, (score, movie) in enumerate(hits, start=1)
        ]
        for source, hits in per_source.items()
    }

    print("\n--- RESULTS (top hits per source) ---")
    print(json.dumps(results, indent=2, ensure_ascii=False))
    print("-------------------------------------")


# ---------------------------------------------------------------------------
# Warm-up
# ---------------------------------------------------------------------------

def warm_up(decision_model):
    """Run one throwaway call per model so the first real query is not slowed
    down by loading the weights.
    """
    decision_model_name = getattr(
        decision_model,
        "model",
        decision_model.__class__.__name__,
    )
    print(f"Loading decision model '{decision_model_name}'...")
    decision_model.route("hi")
    print(f"Decision model '{decision_model_name}' ready.")

    print(f"Loading LLM '{LLM_MODEL}'...")
    ask_llm(system_prompt=DIRECT_PROMPT, user_input="hi", quiet=True)
    print(f"LLM '{LLM_MODEL}' ready.")


# ---------------------------------------------------------------------------
# Pipeline steps
# ---------------------------------------------------------------------------

def handle_direct(query, trace):
    """Answer with the LLM only, without touching the database.

    The answer is streamed to the screen by ask_llm, so it is not printed again here.
    """

    trace.step("Direct answer")
    record_answer_language(trace, query)

    answer = generate_llm_answer(
        system_prompt=with_answer_language(DIRECT_PROMPT, query),
        user_input=query,
    )

    trace.mark("llm_answer_done")

    trace.add(
        answer=answer,
        route=LLM_ANSWER,
    )


def handle_search(
    query,
    keywords,
    filters,
    bm25_search,
    decision_model,
    trace,
):
    """Run per-field BM25 with typed filters,
    then rewrite the results with the LLM.
    """

    # -----------------------------------------------------------------------
    # Search setup (search query is built in the same step)
    # -----------------------------------------------------------------------

    trace.step("Search database")

    print(
        f"Searching: {keywords}"
        + (f" | filters: {filters}" if filters else "")
    )

    filled = decision_model.build_filled(
        keywords,
        filters,
    )

    trace.add(
        keywords=keywords,
        filters=filters,
        filled=filled,
    )

    # -----------------------------------------------------------------------
    # Search plan
    # -----------------------------------------------------------------------

    if PRINT_SEARCH:
        trace.step("Build search plan")

        print_search_plan(
            filled,
            bm25_search,
        )

    # -----------------------------------------------------------------------
    # BM25 database search
    # -----------------------------------------------------------------------

    trace.step("BM25 database search")

    try:
        per_source = bm25_search.search(
            filled,
            limit_per_source=BM25_CONFIG["psm_limit_per_source"] if catalog_format() == "psm-jsonl" else BM25_CONFIG["limit_per_source"],
        )
    except InvalidSearch as error:
        # the search contract rejects the request instead of dropping a condition
        print(f"\nI could not search for that ({error}). Could you rephrase the request?")
        trace.add(route="search_db", result="invalid search", error=str(error))
        return

    trace.mark("database_search_done")

    trace.add(
        results_per_source={
            source: len(hits)
            for source, hits in per_source.items()
        }
    )

    # -----------------------------------------------------------------------
    # Print search results
    # -----------------------------------------------------------------------

    if PRINT_SEARCH:
        trace.step("Print search results")

        print_search_results(per_source)

    # -----------------------------------------------------------------------
    # Decision model
    # -----------------------------------------------------------------------

    trace.step("Decision model")

    # Decision-model hook: filter or transform raw hits before fusion.
    per_source = decision_model.decide(per_source)

    trace.add(
        results_per_source={
            source: len(hits)
            for source, hits in per_source.items()
        }
    )

    # -----------------------------------------------------------------------
    # Fuse results
    # -----------------------------------------------------------------------

    trace.step("Fuse results")

    entries = fuse(
        per_source,
        trace,
    )

    trace.add(
        entries_count=len(entries),
    )

    # -----------------------------------------------------------------------
    # Format context for LLM
    # -----------------------------------------------------------------------

    trace.step("Format LLM context")

    context = format_for_llm(entries)

    trace.add(
        context_length=len(context),
    )

    # -----------------------------------------------------------------------
    # No results
    # -----------------------------------------------------------------------

    if not entries:
        print("\nNo matching movies found in the database.")

        trace.add(
            route="search_db",
            result="no hits",
        )

        return

    # -----------------------------------------------------------------------
    # LLM rewrite
    # -----------------------------------------------------------------------

    trace.step("LLM rewrite")

    # The answer is streamed by ask_llm and written from the database results only.
    answer = write_answer(
        query,
        context,
        trace,
        feedback="",
    )

    trace.mark("llm_answer_done")

    trace.add(
        answer=answer,
    )

    # -----------------------------------------------------------------------
    # Verification
    # -----------------------------------------------------------------------

    trace.step("Verify answer")

    report = verify(
        answer,
        entries,
        trace,
    )

    # -----------------------------------------------------------------------
    # Critique
    # -----------------------------------------------------------------------

    trace.step("Critique answer")

    verdict = critique(
        answer,
        context,
        trace,
    )

    # -----------------------------------------------------------------------
    # Final output
    # -----------------------------------------------------------------------

    trace.step("Show summary")

    # The answer was already streamed above, so only the sources and checks are shown.
    show_summary(
        report,
        verdict,
        entries,
        trace,
    )


# ---------------------------------------------------------------------------
# Answer one query
# ---------------------------------------------------------------------------

def answer_query(query, bm25_search, decision_model):
    """Answer one query with the decision model. Returns the finished trace."""

    # Create the trace before doing any work for this query.
    # This means total timing includes routing and everything after it.
    trace = Trace(query)

    # -------------------------------------------------------------------
    # Routing (FunctionGemma)
    # -------------------------------------------------------------------

    # decision_model.route() opens the "Route query" step itself.
    route = decision_model.route(
        query,
        trace,
    )

    trace.add(
        route=route,
    )

    # -------------------------------------------------------------------
    # Handle selected route
    # -------------------------------------------------------------------

    if route["tool"] == LLM_ANSWER:
        handle_direct(
            query,
            trace,
        )
    else:
        handle_search(
            query,
            keywords=route["query"],
            filters=route.get("filters") or {},
            bm25_search=bm25_search,
            decision_model=decision_model,
            trace=trace,
        )

    trace.finish()

    return trace


# ---------------------------------------------------------------------------
# Benchmark
# ---------------------------------------------------------------------------

def run_benchmark(query, bm25_search, decision_model, llm_router):
    """Run one question through both pipelines and print the times side by side.

    Both use answer_query() with the same prompt, tools and search. The only
    difference is the model that picks the tool: the LLM (llm_router) or the
    decision model.
    """

    print("\n=== LLM ===")
    old = answer_query(
        query,
        bm25_search,
        llm_router,
    )
    old.record["pipeline"] = "LLM"
    old.save("_llm")

    print("\n=== Decision model ===")
    new = answer_query(
        query,
        bm25_search,
        decision_model,
    )
    new.record["pipeline"] = "decision model"
    new.save("_decision_model")

    rows = []
    for trace in (old, new):
        timing = trace.record["timing"]
        routing = next(
            (
                step["seconds"]
                for step in timing["steps"]
                if step["title"] == "Route query"
            ),
            0.0,
        )
        rows.append((
            routing,
            timing["marks"].get("database_search_done"),
            timing["marks"].get("llm_answer_done"),
            timing["total_seconds"],
        ))

    def show(value):
        return f"{value:7.3f} s" if value is not None else "      -  "

    print("\n--- BENCHMARK ---")
    print(f"  {'':<22} {'LLM':>9}   {'Decision model':>14}")
    labels = ("routing", "search done", "answer done", "total")
    for i, label in enumerate(labels):
        print(f"  {label:<22} {show(rows[0][i])}   {show(rows[1][i]):>14}")
    print("-----------------")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def main():
    """Run an interactive chat loop.

    1. Resolve the local or MinIO XML snapshot.
    2. Load or build the per-field BM25 indices.
    3. Create the decision model (configured FunctionGemma router).
    4. Start the LLM runtime and warm up both models.
    5. Loop: read query -> route -> run chosen tool -> print answer.
       In benchmark mode (answer y at the start) every question runs twice,
       once with the LLM picking the tool and once with the decision model,
       and the time is compared.
    """

    print("Starting orchestrator...")
    print("Welcome to the movie assistant. Type 'exit' to quit.")

    # Benchmark mode: every question runs through both pipelines.
    benchmark = input("Benchmark (y/n): ").strip().lower() == "y"

    print("Preparing the dataset and loading models...")
    # Resolve XML input and initialise the BM25 searcher.
    bm25_search = BM25Search()
    print("BM25 indexes ready.")

    # 3. Initialise the FunctionGemma decision model.
    print("Initializing decision model...")
    decision_model = load_decision_model()

    # 4. Start the LLM runtime, then warm up both models.
    start_llm()
    warm_up(decision_model)

    # In benchmark mode the LLM also picks tools, with the same prompt and tools.
    llm_router = None
    if benchmark:
        print(f"Loading benchmark router '{LLM_MODEL}'...")
        benchmark_config = load_yaml("eval.yaml")["benchmark_router"]
        llm_router = DecisionModel(
            model=LLM_MODEL,
            num_predict=benchmark_config["num_predict"],
            think=benchmark_config["think"],
        )
        llm_router.route("hi")
        print(f"Benchmark router '{LLM_MODEL}' ready.")
        print("Benchmark mode: every question runs with the LLM and with the decision model.")
    print("Ready. Type 'exit' to quit.")

    while True:
        query = input("\nYou: ").strip()

        if query.lower() in EXIT_COMMANDS:
            break

        if not query:
            continue

        if benchmark:
            run_benchmark(
                query,
                bm25_search,
                decision_model,
                llm_router,
            )
            continue

        trace = answer_query(
            query,
            bm25_search,
            decision_model,
        )

        # Save the timing into the JSON, then print the summary.
        trace.save()
        trace.print_timing_summary()


if __name__ == "__main__":
    main()
