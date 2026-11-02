from pathlib import Path

from bm25 import create_index
from dense import create_dense_index
from hybrid import Hybrid
from models.generation import generate_llm_answer as ask_llm, start_llm
from query_builder import build_system_prompt, load_template, parse_filled_query, run_query
from rerank import create_reranker

CANDIDATES = 30

RECOMMEND_PROMPT = (
    "You recommend movies using only the provided database results. "
    "If there are no results, say so clearly."
)


def format_results(results):
    if not results:
        return "No matching movies were found."

    lines = []
    for score, movie in results:
        lines.append(
            f"- {movie['title']} ({movie['releaseDate'] or 'unknown year'}) "
            f"[rerank score: {score:.2f}]\n"
            f"  {movie['description'] or 'No description available.'}"
        )
    return "\n".join(lines)


def main():
    bm25_index = create_index(Path(__file__).parent.parent / "data" / "advanced_rag" / "movies_dvb-i.xml")
    dense_index = create_dense_index(bm25_index.movies)
    index = Hybrid(bm25_index, dense_index)
    reranker = create_reranker()
    template = load_template()
    system_prompt = build_system_prompt(template)
    start_llm()

    print("Movie search ready. Type 'exit' to quit.")
    while True:
        query = input("\nYou: ").strip()
        if query.lower() in {"exit", "quit"}:
            break
        if not query:
            continue

        filled_xml = ask_llm(system_prompt=system_prompt, user_input=query)
        filled = parse_filled_query(filled_xml, template)

        if not filled:
            print("[Could not parse template, searching raw query]")
            filled = [(template["keywords"], query)]

        candidates = run_query(index, filled, limit=CANDIDATES)
        results = reranker.rerank(query, candidates, limit=5)
        ask_llm(
            system_prompt=RECOMMEND_PROMPT,
            user_input=query,
            db_output=format_results(results),
        )


if __name__ == "__main__":
    main()