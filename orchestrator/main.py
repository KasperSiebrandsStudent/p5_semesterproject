"""Interactive entry point for the graph-based orchestrator.

Run from the project root:

    python -m orchestrator.main
"""

import re

from config import load_yaml
from data.downloader import download_and_prepare
from models.decision import DecisionModel, load_decision_model
from models.generation import start_llm
from models.llm import MODEL as LLM_MODEL, ask_llm
from retrieval.bm25 import BM25Search

from orchestrator.graph import answer_query, build_graph
from orchestrator.nodes import DIRECT_PROMPT
from orchestrator.state import RECENT_CHAT_TURNS

EXIT_COMMANDS = {"exit", "quit"}



# Warm-up
def warm_up(decision_model):
    """One throwaway call per model so the first real query is not slowed
    down by loading the weights.
    """
    name = getattr(decision_model, "model", decision_model.__class__.__name__)
    print(f"Loading decision model '{name}'...")
    decision_model.route("hi")
    print(f"Decision model '{name}' ready.")

    print(f"Loading LLM '{LLM_MODEL}'...")
    ask_llm(system_prompt=DIRECT_PROMPT, user_input="hi", quiet=True)
    print(f"LLM '{LLM_MODEL}' ready.")



# Benchmark llm vs decision model

def run_benchmark(query, llm_graph, decision_graph):
    """Run one question through both graphs and print the times side by side.

    Both graphs are identical; only the model that picks the tool differs.
    """
    print("\n=== LLM ===")
    old = answer_query(llm_graph, query)
    old.record["pipeline"] = "LLM"
    old.save("_llm")

    print("\n=== Decision model ===")
    new = answer_query(decision_graph, query)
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


# Main
def main():
    print("Starting orchestrator...")
    print("Welcome to the movie assistant. Type 'exit' to quit.")

    benchmark = input("Benchmark (y/n): ").strip().lower() == "y"

    print("Preparing dataset...")
    download_and_prepare()
    print("Dataset ready.")

    print("Loading BM25 indexes...")
    bm25_search = BM25Search()
    print("BM25 indexes ready.")

    # Live TV: keep the programme guides fresh in the background
    from data.psm.live import GUIDE
    GUIDE.start()

    print("Initializing decision model...")
    decision_model = load_decision_model()

    start_llm()
    warm_up(decision_model)

    decision_graph = build_graph(bm25_search, decision_model)

    llm_graph = None
    
    if benchmark:
        print(f"Loading benchmark router '{LLM_MODEL}'...")
        cfg = load_yaml("eval.yaml")["benchmark_router"]
        
        llm_router = DecisionModel(
            model=LLM_MODEL,
            num_predict=cfg["num_predict"],
            think=cfg["think"],
        )
        llm_router.route("hi")
        llm_graph = build_graph(bm25_search, llm_router)
        print(f"Benchmark router '{LLM_MODEL}' ready.")
        print("Benchmark mode: every question runs with the LLM and with the decision model.")

    print("Ready. Type 'exit' to quit.")
    history = []
    history_summary = ""
    viewer_country = None

    while True:
        query = input("\nYou: ").strip()

        if query.lower() in EXIT_COMMANDS:
            break
        if not query:
            continue

        if benchmark:
            run_benchmark(query, llm_graph, decision_graph)
            continue

        if viewer_country is None or query.lower() == "country":
            while True:
                viewer_country = input("Country where you are watching (two-letter code, e.g. DK): ").strip().upper()
                if re.fullmatch(r"[A-Z]{2}", viewer_country):
                    break
                print("Please enter a two-letter country code.")
            if query.lower() == "country":
                continue

        recent = [(question[:1500], reply[:3000])
                  for question, reply in history[-(RECENT_CHAT_TURNS + 1):]]
        trace = answer_query(decision_graph, query, recent, history_summary, viewer_country=viewer_country)
        if response := trace.record["answer"]:
            history.append((query, response))
            history_summary = trace.history_summary
        trace.save()
        trace.print_timing_summary()


if __name__ == "__main__":
    main()
