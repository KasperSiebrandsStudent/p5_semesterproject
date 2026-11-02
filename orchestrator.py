"""
Top‑level interactive orchestrator for the project.

The script stitches together the following building blocks:

* :mod:`data.downloader` – download and prepare the dataset.
* :mod:`retrieval.bm25.BM25Search` – pre‑indexed BM25 over the two PSM sources.
* :class:`models.decision.DecisionModel` – user‑supplied logic that decides which
  hits to keep.
* :mod:`models.generation` – LLM answer generation.

All of the heavy lifting for understanding the user query, running the
BM25 search and formatting results is still handled by the original
``bm25.orchestrator`` code.  We simply inject the decision‑model step
between the raw BM25 results and the final answer.
"""

# Import public interfaces from the new packages.
from data.downloader import download_and_prepare
from models.decision import DecisionModel
from models.generation import generate_llm_answer, start_llm

# Import the original BM25 orchestrator helpers.  We keep the
# implementation largely unchanged but add a hook for the decision
# model.
from retrieval.bm25 import (
    understand,
    fuse,
    format_for_llm,
    write_answer,
    verify,
    critique,
    show_summary,
    BM25Search,
)
from models.query_builder import build_system_prompt, load_template
from eval.tracing import Trace

# ---------------------------------------------------------------------------
# Configuration – can be tweaked by the user if needed.
# ---------------------------------------------------------------------------

# Number of hits per source that the BM25 wrapper will fetch.
# Matches the constant used in the original orchestrator.
BM25_LIMIT_PER_SOURCE = 5

# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def main():
    """Run an interactive chat loop.

    The flow is:

    1. Start the LLM runtime.
    2. Load the BM25 indices.
    3. Create a DecisionModel instance.
    4. Loop: read user query → parse → BM25 search → decide → answer.
    """

    # 1. Prepare the dataset (downloads if missing).  The returned DataFrame
    #    is not used directly by this script – the original BM25 indices
    #    already point to the CSV files in ``data/bm25``.
    download_and_prepare()

    # 2. Initialise the BM25 searcher.
    bm25_search = BM25Search()

    # 3. Initialise the decision model.  Subclass :class:`DecisionModel`
    #    in another module and replace this line to change behaviour.
    decision_model = DecisionModel()

    # 4. Start the LLM runtime.
    start_llm()

    # Load the query template and build the system prompt.
    template = load_template()
    system_prompt = build_system_prompt(template)

    print("Ready. Type 'exit' to quit.")

    while True:
        query = input("\nYou: ").strip()
        if query.lower() in {"exit", "quit"}:
            break
        if not query:
            continue

        trace = Trace(query)

        # Understand the query – returns either a filled query or a direct answer.
        filled, direct = understand(query, template, system_prompt, trace)
        if direct is not None:
            print(f"\n{direct}")
            trace.save()
            continue

        # Run BM25 against all sources.
        per_source = bm25_search.search(filled, limit_per_source=BM25_LIMIT_PER_SOURCE)

        # Decision‑model hook – user can filter/transform the raw hits.
        per_source = decision_model.decide(per_source)

        # Fuse the sources into a single ranked list.
        entries = fuse(per_source, trace)

        # Prepare a text snippet of the results for the LLM.
        context = format_for_llm(entries)

        # Generate the answer.
        answer = write_answer(query, context, trace, feedback="")

        # Post‑processing checks.
        report = verify(answer, entries, trace)
        verdict = critique(answer, context, trace)
        show_summary(report, verdict, entries, trace)

        trace.save()


if __name__ == "__main__":
    main()
