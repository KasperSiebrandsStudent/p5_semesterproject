"""
Top-level interactive orchestrator for the project.

Pipeline:

    user query
      -> FunctionGemma picks a tool (search_db or llm_answer)
      -> search_db:  BM25 search + typed filters -> decide -> fuse -> LLM rewrite -> checks
      -> llm_answer: LLM answers directly, no search

Building blocks:

* :mod:`data.downloader` - download and prepare the dataset.
* :mod:`retrieval.bm25` - BM25 search and the answer/check helpers.
* :class:`models.decision.DecisionModel` - FunctionGemma router, builds the
  structured search, and the filter hook ``decide``.
* :mod:`models.generation` - LLM answer generation.
"""

from data.downloader import download_and_prepare
from models.decision import DecisionModel
from models.generation import generate_llm_answer, start_llm
from models.tool import LLM_ANSWER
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

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Number of hits per source that the BM25 wrapper will fetch.
BM25_LIMIT_PER_SOURCE = 5

# System prompt used when FunctionGemma routes a query to llm_answer.
DIRECT_PROMPT = (
    "You are a friendly movie assistant. Answer briefly in one or two plain sentences. "
    "Never name movies from memory and never output XML."
)

EXIT_COMMANDS = {"exit", "quit"}


# ---------------------------------------------------------------------------
# Pipeline steps
# ---------------------------------------------------------------------------

def handle_direct(query, trace):
    """Answer with the LLM only, without touching the database."""
    trace.step("Direct answer")
    answer = generate_llm_answer(system_prompt=DIRECT_PROMPT, user_input=query)
    trace.add(answer=answer, route=LLM_ANSWER)
    print(f"\n{answer}")


def handle_search(query, keywords, filters, bm25_search, decision_model, trace):
    """Run BM25 with typed filters, then rewrite the results with the LLM."""
    trace.step("Search database")
    print(f"Searching: {keywords}" + (f" | filters: {filters}" if filters else ""))

    filled = decision_model.build_filled(keywords, filters)
    per_source = bm25_search.search(filled, limit_per_source=BM25_LIMIT_PER_SOURCE)

    # Decision-model hook: filter or transform raw hits before fusion.
    per_source = decision_model.decide(per_source)

    entries = fuse(per_source, trace)
    context = format_for_llm(entries)

    if not entries:
        print("\nNo matching movies found in the database.")
        trace.add(route="search_db", result="no hits")
        return

    # LLM rewrite step: the answer is written from the database results only.
    answer = write_answer(query, context, trace, feedback="")

    report = verify(answer, entries, trace)
    verdict = critique(answer, context, trace)

    print(f"\n{answer}")
    show_summary(report, verdict, entries, trace)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def main():
    """Run an interactive chat loop.

    1. Prepare the dataset (downloads if missing).
    2. Load the BM25 indices.
    3. Create the decision model (FunctionGemma router).
    4. Start the LLM runtime.
    5. Loop: read query -> route -> run chosen tool -> print answer.
    """

    # 1. Prepare the dataset. The BM25 indices already point to the CSV files
    #    in data/bm25, so the returned DataFrame is not used here.
    download_and_prepare()

    # 2. Initialise the BM25 searcher.
    bm25_search = BM25Search()

    # 3. Initialise the decision model (loads FunctionGemma).
    decision_model = DecisionModel()

    # 4. Start the LLM runtime.
    start_llm()

    print("Ready. Type 'exit' to quit.")

    while True:
        query = input("\nYou: ").strip()
        if query.lower() in EXIT_COMMANDS:
            break
        if not query:
            continue

        trace = Trace(query)

        # 5a. FunctionGemma decides which tool handles the query.
        route = decision_model.route(query, trace)

        if route["tool"] == LLM_ANSWER:
            handle_direct(query, trace)
        else:
            handle_search(
                query,
                keywords=route["query"],
                filters=route.get("filters") or {},
                bm25_search=bm25_search,
                decision_model=decision_model,
                trace=trace,
            )

        trace.save()


if __name__ == "__main__":
    main()