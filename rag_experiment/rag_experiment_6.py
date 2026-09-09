# rag_experiment_6.py

# Libraries
from data_helpers import search_multi, count_documents
from llm import start_llm, ask_llm


def rewrite_search_prompt():
    return (
        "You are a search query rewriter for a keyword database of movie "
        "titles, plots, genres, cast and keywords.\n\n"

        "Rewrite the user's request into a short search query optimized "
        "for keyword search.\n\n"

        "IMPORTANT:\n"
        "- Exact words matter because the database uses keyword matching.\n"
        "- Remove filler words such as 'movie', 'film', 'with', 'about', "
        "'the', 'what', 'which', 'find', 'looking for', 'plot'.\n"
        "- If the user describes something that has a well-known specific "
        "name, use that specific name.\n"
        "- Do not add information that is not implied by the user's request.\n"
        "- Do not add genres unless the user explicitly asks for a genre.\n"
        "- Do not add words such as 'plot' unless they are necessary to "
        "identify the movie.\n\n"

        "FIELD-SPECIFIC SEARCH:\n"
        "- If the user asks for a movie with a specific actor or actress, "
        "output 'cast: Full Name'.\n"
        "- If the user asks for movies starring a specific actor or actress, "
        "output 'cast: Full Name'.\n"
        "- If the user asks who is in a movie, use the cast field.\n"
        "- Preserve the person's full name.\n\n"

        "Examples:\n"
        "'movie with black and white dogs' -> 'dalmatian dog'\n"
        "'movie with black and white spotted dogs' -> 'dalmatian dog'\n"
        "'film about spotted dogs' -> 'dalmatian dog'\n"
        "'movie about a shark' -> 'shark'\n"
        "'movies with space travel' -> 'space travel'\n"
        "'101 dalmatians' -> '101 dalmatians'\n"
        "'movie with Leonardo DiCaprio' -> 'cast: Leonardo DiCaprio'\n"
        "'movies starring Leonardo DiCaprio' -> 'cast: Leonardo DiCaprio'\n"
        "'a film with Tom Hanks' -> 'cast: Tom Hanks'\n"
        "'movies with Brad Pitt' -> 'cast: Brad Pitt'\n\n"

        "Output ONLY the search query. Nothing else."
    )


def movie_assistant_prompt():
    return (
        "You are a movie assistant.\n\n"

        "Use ONLY the information explicitly present in the section "
        "'Database results'.\n\n"

        "Your job is to identify which retrieved movies fit the user's "
        "original question and explain why.\n\n"

        "IMPORTANT RULES:\n"
        "- Never invent a movie that is not in Database results.\n"
        "- Never invent plot details, characters, animals, relationships, "
        "visual characteristics, events or other facts.\n"
        "- Do not assume something is true just because it is likely true "
        "in the real movie.\n"
        "- If the database does not explicitly provide enough information "
        "to determine whether a movie fits, say that there is not enough "
        "information in the database.\n"
        "- Base your understanding of the user's request ONLY on User input.\n"
        "- The Rewritten query is an internal search query and may contain "
        "assumptions. Never treat it as something the user said.\n"
        "- Never quote or attribute the rewritten query to the user.\n\n"

        "If one or more movies clearly fit, list them and explain the match "
        "using only facts explicitly present in Database results.\n\n"

        "If none of the retrieved movies clearly fit, say so clearly.\n"
    )


def build_context(results):
    context = ""

    for r in results:
        title = r["document"].split(". ", 1)[0]

        context += (
            f"- {r['document']}\n"
            f"  [DEBUG: matched {r.get('matches', '?')} search terms"
        )

        if "matched_terms" in r:
            context += f": {', '.join(r['matched_terms'])}"

        context += "]\n"

    return context


if __name__ == "__main__":

    print("experiment 6 now running")

    start_llm()

    print("no-vector store holds", count_documents(), "documents")

    while True:

        user_query = input("\nsearch (empty to stop): ")

        if user_query == "":
            break

        # ============================================================
        # STEP 1 - USER INPUT
        # ============================================================

        print("\n" + "=" * 70)
        print("STEP 1 - USER INPUT")
        print("=" * 70)

        print(user_query)

        # ============================================================
        # STEP 2 - LLM REWRITE
        # ============================================================

        print("\n" + "=" * 70)
        print("STEP 2 - LLM REWRITE")
        print("=" * 70)

        print("rewriting...")

        llm_rewrite = ask_llm(
            system_prompt=rewrite_search_prompt(),
            user_input=user_query,
            think_effort=False
        )

        # Clean accidental whitespace/newlines
        llm_rewrite = llm_rewrite.strip()

        print("[REWRITE]")
        print(llm_rewrite)

        # ============================================================
        # STEP 3 - DATABASE SEARCH
        # ============================================================

        print("\n" + "=" * 70)
        print("STEP 3 - DATABASE SEARCH")
        print("=" * 70)

        print(f"Search query: {llm_rewrite}")
        print("per_term_limit: 50")
        print("max_results: 20")

        results = search_multi(
            llm_rewrite,
            per_term_limit=50,
            max_results=20
        )

        # ============================================================
        # STEP 4 - RETRIEVED DATABASE RESULTS
        # ============================================================

        print("\n" + "=" * 70)
        print("STEP 4 - RETRIEVED DATABASE RESULTS")
        print("=" * 70)

        if not results:
            print("NO RESULTS FOUND")

        else:
            for i, r in enumerate(results, 1):

                title = r["document"].split(". ", 1)[0]

                print(
                    f"{i:02d}. {title}"
                    f" | matches={r.get('matches', '?')}"
                )

                if "matched_terms" in r:
                    print(
                        f"    matched terms: "
                        f"{', '.join(r['matched_terms'])}"
                    )

        # ============================================================
        # STEP 5 - CONTEXT SENT TO ANSWERING LLM
        # ============================================================

        movie_context = build_context(results)

        print("\n" + "=" * 70)
        print("STEP 5 - CONTEXT SENT TO ANSWERING LLM")
        print("=" * 70)

        print(movie_context)

        # ============================================================
        # STEP 6 - FINAL LLM ANSWER
        # ============================================================

        print("\n" + "=" * 70)
        print("STEP 6 - FINAL LLM ANSWER")
        print("=" * 70)

        llm_response = ask_llm(
            system_prompt=movie_assistant_prompt(),
            user_input=user_query,
            llm_rewrite=llm_rewrite,
            db_output=movie_context
        )

        print(llm_response)

        # ============================================================
        # PIPELINE SUMMARY
        # ============================================================

        print("\n" + "=" * 70)
        print("PIPELINE SUMMARY")
        print("=" * 70)

        print(f"User input : {user_query}")
        print(f"Rewrite    : {llm_rewrite}")
        print(f"DB results : {len(results)}")

        print("=" * 70)