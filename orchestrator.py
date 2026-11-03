"""
Top-level interactive orchestrator for the project.

Pipeline:

    user query
      -> FunctionGemma or Jev picks a tool (search_db or llm_answer)
      -> search_db:  per-field BM25 + typed filters -> decide -> fuse -> LLM rewrite -> checks
      -> llm_answer: LLM answers directly, no search

Building blocks:

* :mod:`data.downloader` - download and prepare the dataset.
* :mod:`retrieval.bm25` - BM25 search and the answer/check helpers.
* :mod:`retrieval.bm25_core` - per-field BM25 index, configured by search_fields.yaml.
* :mod:`models.decision` - FunctionGemma or Jev router (DECISION_MODEL in .env) and search builder.
* :mod:`models.generation` - LLM answer generation.
"""

import json

from data.downloader import download_and_prepare
from models.decision import load_decision_model
from models.generation import generate_llm_answer, start_llm
from models.llm import ask_llm
from models.query_builder import build_system_prompt, load_template, matches
from models.tool import LLM_ANSWER, SEARCH_DB
from retrieval.bm25 import (
    BM25Search,
    understand,
    fuse,
    format_for_llm,
    write_answer,
    verify,
    critique,
    show_summary,
)
from eval.tracing import Trace


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Number of hits per source that the BM25 wrapper will fetch.
BM25_LIMIT_PER_SOURCE = 5

# Set to False to silence the search plan and result printing.
PRINT_SEARCH = True

# System prompt used when the router sends a query to llm_answer.
DIRECT_PROMPT = (
    "You are a friendly movie assistant. Answer in one or two plain sentences, "
    "and briefly say why your answer fits the question. "
    "Never name movies from memory and never output XML."
)

EXIT_COMMANDS = {"exit", "quit"}

# Type "benchmark <question>" to run the question through the old pipeline
# and the decision-model pipeline, and compare the time.
BENCHMARK_COMMAND = "benchmark"

# The old pipeline lets the LLM fill the XML template from this prompt.
OLD_TEMPLATE = load_template()
OLD_SYSTEM_PROMPT = build_system_prompt(OLD_TEMPLATE)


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
    down by loading the weights. Nothing is printed or traced.
    """
    print("Warming up models...")

    decision_model.route("hi")
    ask_llm(system_prompt=DIRECT_PROMPT, user_input="hi", quiet=True)

    print("Models ready.")


# ---------------------------------------------------------------------------
# Pipeline steps
# ---------------------------------------------------------------------------

def handle_direct(query, trace):
    """Answer with the LLM only, without touching the database.

    The answer is streamed to the screen by ask_llm, so it is not printed again here.
    """

    trace.step("Direct answer")

    answer = generate_llm_answer(
        system_prompt=DIRECT_PROMPT,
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

    per_source = bm25_search.search(
        filled,
        limit_per_source=BM25_LIMIT_PER_SOURCE,
    )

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
    # Routing (FunctionGemma or Jev)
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


def answer_query_old(query, bm25_search, decision_model):
    """Answer one query with the pipeline from before the decision model.

    One LLM call (understand) fills the XML search fields or answers directly,
    then BM25 -> fuse -> LLM answer -> checks. Returns the finished trace.
    """

    trace = Trace(query)

    filled, direct = understand(
        query,
        OLD_TEMPLATE,
        OLD_SYSTEM_PROMPT,
        trace,
    )

    if direct is not None:
        print(f"\n{direct}")
        trace.mark("llm_answer_done")
        trace.add(route=LLM_ANSWER)
        trace.finish()
        return trace

    trace.step("BM25 database search")

    per_source = bm25_search.search(
        filled,
        limit_per_source=BM25_LIMIT_PER_SOURCE,
    )

    trace.mark("database_search_done")

    per_source = decision_model.decide(per_source)
    entries = fuse(per_source, trace)
    context = format_for_llm(entries)

    if not entries:
        print("\nNo matching movies found in the database.")
    else:
        answer = write_answer(
            query,
            context,
            trace,
            feedback="",
        )
        trace.mark("llm_answer_done")
        report = verify(answer, entries, trace)
        verdict = critique(answer, context, trace)
        show_summary(report, verdict, entries, trace)

    trace.add(route=SEARCH_DB)
    trace.finish()

    return trace


# ---------------------------------------------------------------------------
# Benchmark
# ---------------------------------------------------------------------------

def run_benchmark(query, bm25_search, decision_model):
    """Run one question through both pipelines and print the times side by side."""

    print("\n=== Without decision model (old pipeline) ===")
    old = answer_query_old(
        query,
        bm25_search,
        decision_model,
    )
    old.record["pipeline"] = "without decision model"
    old.save("_without")

    print("\n=== With decision model ===")
    new = answer_query(
        query,
        bm25_search,
        decision_model,
    )
    new.record["pipeline"] = "with decision model"
    new.save("_with")

    rows = []
    for trace in (old, new):
        timing = trace.record["timing"]
        routing = next(
            (
                step["seconds"]
                for step in timing["steps"]
                if step["title"] in ("Understand intent", "Route query")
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
    print(f"  {'':<22} {'without':>9}   {'with':>9}")
    labels = ("routing", "search done", "answer done", "total")
    for i, label in enumerate(labels):
        print(f"  {label:<22} {show(rows[0][i])}   {show(rows[1][i])}")
    print("-----------------")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def main():
    """Run an interactive chat loop.

    1. Prepare the dataset (downloads if missing).
    2. Load the per-field BM25 indices.
    3. Create the decision model (FunctionGemma or Jev router, see .env).
    4. Start the LLM runtime and warm up both models.
    5. Loop: read query -> route -> run chosen tool -> print answer.
       "benchmark <question>" runs the question through both pipelines.
    """

    print("Welcome to the movie assistant. Type 'exit' to quit.")

    print("Preparing the dataset and loading models...")
    # 1. Prepare the dataset. The BM25 indices already point to the CSV files
    #    in data/bm25, so the returned DataFrame is not used here.
    download_and_prepare()

    # 2. Initialise the BM25 searcher.
    bm25_search = BM25Search()

    # 3. Initialise the decision model (FunctionGemma or Jev, set in .env).
    decision_model = load_decision_model()

    # 4. Start the LLM runtime, then warm up both models.
    start_llm()
    warm_up(decision_model)

    print("Ready. Type 'exit' to quit, or 'benchmark <question>' to compare the pipelines.")

    while True:
        query = input("\nYou: ").strip()

        if query.lower() in EXIT_COMMANDS:
            break

        if not query:
            continue

        if query.lower().startswith(BENCHMARK_COMMAND):
            question = query[len(BENCHMARK_COMMAND):].strip(" :")
            if not question:
                question = input("Question to benchmark: ").strip()
            if question:
                run_benchmark(
                    question,
                    bm25_search,
                    decision_model,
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