"""Connect DVB-I XML, BM25 retrieval, and the Ollama LLM."""

from pathlib import Path

from bm25 import create_index
from llm import ask_llm, start_llm


def format_results(results):
    if not results:
        return "No matching movies were found."

    lines = []
    for score, movie in results:
        lines.append(
            f"- {movie['title']} ({movie['releaseDate'] or 'unknown year'}) "
            f"[BM25 score: {score:.2f}]\n"
            f"  {movie['description'] or 'No description available.'}"
        )
    return "\n".join(lines)


def main():
    catalogue = Path(__file__).parent / "movies_dvb-i.xml"
    index = create_index(catalogue)
    start_llm()

    print("Movie search ready. Type 'exit' to quit.")
    while True:
        query = input("\nYou: ").strip()
        if query.lower() in {"exit", "quit"}:
            break
        if not query:
            continue

        rewrite = ask_llm(
            system_prompt=(
                "Turn the user's request into 5-10 search keywords for a movie catalogue. "
                "Include synonyms and related genres. Output only the keywords, space-separated."
            ),
            user_input=query,
        )

        results = index.search(rewrite, limit=5)
        database_results = format_results(results)
        ask_llm(
            system_prompt=(
                "You recommend movies using only the provided database results. "
                "If there are no results, say so clearly."
            ),
            user_input=query,
            db_output=database_results,
        )


if __name__ == "__main__":
    main()