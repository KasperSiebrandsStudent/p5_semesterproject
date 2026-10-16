from pathlib import Path

from bm25 import create_index
from llm import ask_llm, start_llm
from query_builder import build_system_prompt, load_template, parse_filled_query, run_query

RECOMMEND_PROMPT = (
    "You recommend movies using only the provided database results. "
    "If there are no results, say so clearly."
    " Preserve person names exactly as provided. Give at most two short recommendations."
    " If there are no results, do not repeat or invent any names."
)


def format_results(results):
    if not results:
        return "No matching movies were found."

    lines = []
    for score, movie in results:
        lines.append(
            f"- {movie['title']} ({movie['releaseDate'] or 'unknown year'}) "
            f"[BM25 score: {score:.2f}]\n"
            f"  Cast: {movie['cast']}\n"
            f"  Genres: {movie['genres']}\n"
            f"  Average user rating: {movie['rating'] or 'Not rated'}\n"
            f"  {movie['description'] or 'No description available.'}"
        )
    return "\n".join(lines)


def main():
    index = create_index(Path(__file__).parent / "movies_dvb-i.xml")
    template = load_template()
    system_prompt = build_system_prompt(template)
    start_llm()

    print("Movie search med syntetisk data ready. Type 'exit' to quit.")
    while True:
        query = input("\nYou: ").strip()
        if query.lower() in {"exit", "quit"}:
            break
        if not query:
            continue

        filled_xml = ask_llm(system_prompt=system_prompt, user_input=query)
        filled = parse_filled_query(filled_xml, template, query)

        if not filled:
            print("[Could not parse template, searching raw query]")
            filled = [(template["keywords"], query)]

        results = run_query(index, filled, limit=5)
        ask_llm(
            system_prompt=RECOMMEND_PROMPT,
            user_input=query,
            db_output=format_results(results),
        )


if __name__ == "__main__":
    main()
