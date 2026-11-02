# rag_experiment_6.py

# ============================================================
# EXPERIMENT 6
#
# User input
#      ↓
# LLM query rewrite
#      ↓
# No-vector structured / keyword retrieval
#      ↓
# LLM answer
#
# NO vector search
# NO embeddings for retrieval
# NO agentic loop
# ============================================================


# ============================================================
# LIBRARIES
# ============================================================

from data_helpers import search_multi, count_documents
from models.generation import generate_llm_answer as ask_llm, start_llm


# ============================================================
# SEARCH REWRITE PROMPT
# ============================================================

def rewrite_search_prompt():

    return (

        "You are a search query rewriter for a movie database.\n\n"

        "The database contains:\n"
        "- movie title\n"
        "- plot\n"
        "- genres\n"
        "- cast\n"
        "- director\n"
        "- keywords\n"
        "- release date\n"
        "- average rating\n\n"


        "Your task is to convert the user's request into a short "
        "deterministic search query.\n\n"


        "IMPORTANT:\n"
        "- Output ONLY the search query.\n"
        "- Do not explain anything.\n"
        "- Do not invent information.\n"
        "- Do not add facts that the user did not request.\n"
        "- Use structured fields whenever the user asks for structured "
        "movie information.\n"
        "- Multiple filters mean ALL filters must match.\n\n"


        # ====================================================
        # CAST
        # ====================================================

        "CAST:\n"

        "If the user asks for a movie with an actor or actress:\n"
        "cast: Full Name\n\n"

        "If the user asks for movies containing multiple specific actors:\n"
        "cast: Actor One + Actor Two\n\n"


        # ====================================================
        # GENRE
        # ====================================================

        "GENRE:\n"

        "If the user explicitly requests a genre:\n"
        "genre: GenreName\n\n"

        "If multiple genres are explicitly required:\n"
        "genre: Genre One + Genre Two\n\n"


        # ====================================================
        # DIRECTOR
        # ====================================================

        "DIRECTOR:\n"

        "If the user asks for a movie directed by someone:\n"
        "director: Full Name\n\n"


        # ====================================================
        # RELEASE YEAR
        # ====================================================

        "YEAR:\n"

        "The year field refers to the movie's RELEASE YEAR.\n\n"

        "For a specific year:\n"
        "year: 1999\n\n"

        "For a decade:\n"
        "year: 1990s\n\n"

        "IMPORTANT:\n"
        "Do not use year: for a year merely mentioned in the plot.\n\n"


        # ====================================================
        # RATING FILTER
        # ====================================================

        "RATING FILTERS:\n"

        "For explicit rating thresholds:\n\n"

        "above 4 -> rating: >4\n"
        "at least 4 -> rating: >=4\n"
        "below 3 -> rating: <3\n"
        "at most 3 -> rating: <=3\n"
        "exactly 4 -> rating: =4\n\n"


        # ====================================================
        # RANKING
        # ====================================================

        "RANKING:\n"

        "Ranking is different from filtering.\n\n"

        "If the user asks for the BEST or HIGHEST rated movie:\n"
        "sort: rating_desc limit: 1\n\n"

        "If the user asks for the LOWEST rated movie:\n"
        "sort: rating_asc limit: 1\n\n"

        "If the user asks for the TOP 5 highest rated movies:\n"
        "sort: rating_desc limit: 5\n\n"

        "If the user asks for the NEWEST movie:\n"
        "sort: year_desc limit: 1\n\n"

        "If the user asks for the OLDEST movie:\n"
        "sort: year_asc limit: 1\n\n"

        "If the user asks for the 5 newest movies:\n"
        "sort: year_desc limit: 5\n\n"


        # ====================================================
        # IMPORTANT COMBINATION RULE
        # ====================================================

        "COMBINING FILTERS AND RANKING:\n"

        "A ranking can be combined with filters.\n\n"

        "Example:\n"
        "'best rated Leonardo DiCaprio movie'\n"
        "-> cast: Leonardo DiCaprio sort: rating_desc limit: 1\n\n"

        "Example:\n"
        "'best rated Leonardo DiCaprio romance movie'\n"
        "-> cast: Leonardo DiCaprio genre: Romance "
        "sort: rating_desc limit: 1\n\n"

        "Example:\n"
        "'best comedy movie from the 1990s'\n"
        "-> year: 1990s genre: Comedy sort: rating_desc limit: 1\n\n"

        "Example:\n"
        "'top 5 horror movies rated above 4'\n"
        "-> genre: Horror rating: >4 sort: rating_desc limit: 5\n\n"


        # ====================================================
        # GENERAL KEYWORD SEARCH
        # ====================================================

        "GENERAL SEARCH:\n"

        "For plot, topic, object, animal, event, theme or keyword "
        "requests, use normal keywords.\n\n"

        "Examples:\n"

        "'movie about a shark'\n"
        "-> shark\n\n"

        "'movie about space travel'\n"
        "-> space travel\n\n"

        "'movie with black and white spotted dogs'\n"
        "-> dalmatian dog\n\n"

        "'101 dalmatians'\n"
        "-> 101 dalmatians\n\n"


        # ====================================================
        # MORE EXAMPLES
        # ====================================================

        "MORE EXAMPLES:\n"

        "'movie with Leonardo DiCaprio'\n"
        "-> cast: Leonardo DiCaprio\n\n"

        "'movies starring Tom Hanks'\n"
        "-> cast: Tom Hanks\n\n"

        "'I want a romance movie'\n"
        "-> genre: Romance\n\n"

        "'I want a horror movie'\n"
        "-> genre: Horror\n\n"

        "'a 90s comedy'\n"
        "-> year: 1990s genre: Comedy\n\n"

        "'a romance movie rated above 4'\n"
        "-> genre: Romance rating: >4\n\n"

        "'a movie from 1999 rated at least 4'\n"
        "-> year: 1999 rating: >=4\n\n"

        "'a Spielberg movie'\n"
        "-> director: Steven Spielberg\n\n"

        "'best rated Leonardo DiCaprio movie'\n"
        "-> cast: Leonardo DiCaprio "
        "sort: rating_desc limit: 1\n\n"

        "'highest rated Tom Hanks comedy'\n"
        "-> cast: Tom Hanks genre: Comedy "
        "sort: rating_desc limit: 1\n\n"

        "'newest Christopher Nolan movie'\n"
        "-> director: Christopher Nolan "
        "sort: year_desc limit: 1\n\n"

        "'top 10 romance movies'\n"
        "-> genre: Romance sort: rating_desc limit: 10\n\n"

        "'best horror movie from the 2000s'\n"
        "-> year: 2000s genre: Horror "
        "sort: rating_desc limit: 1\n\n"

        "Output ONLY the search query."
    )


# ============================================================
# MOVIE ANSWER PROMPT
# ============================================================

def movie_assistant_prompt():

    return (

        "You are a movie assistant.\n\n"

        "Use ONLY the information explicitly present in "
        "'Database results'.\n\n"

        "Your job is to answer the user's original question using "
        "the retrieved database results.\n\n"


        "IMPORTANT RULES:\n"

        "- Never invent a movie that is not in Database results.\n"

        "- Never invent plot details, characters, animals, "
        "relationships, events or other facts.\n"

        "- Do not assume something is true just because it is "
        "likely true in the real movie.\n"

        "- If the database does not provide enough information, "
        "say so.\n"

        "- Base your understanding of the request ONLY on User input.\n"

        "- The rewritten query is an internal search representation. "
        "Do not treat it as something the user said.\n"

        "- Never quote or attribute the rewritten query to the user.\n\n"


        "FIELD RULES:\n"

        "- Genre claims must come from the Genres field.\n"

        "- Actor claims must come from the Cast field.\n"

        "- Director claims must come from the Director field.\n"

        "- Release-year claims must come from Release date.\n"

        "- Rating claims must come from Average rating.\n\n"


        "RANKING RULES:\n"

        "- If the database results are already sorted by rating, "
        "the first result is the highest-rated among the retrieved "
        "matching movies.\n"

        "- If the database results are already sorted by release year "
        "descending, the first result is the newest among the "
        "retrieved matching movies.\n"

        "- Do not claim that a movie is the best or highest-rated "
        "movie in the entire world. Only say it is the highest-rated "
        "among the database results that match the request.\n\n"


        "If one or more movies clearly fit, list them and explain "
        "the match using only facts explicitly present in the "
        "Database results.\n\n"

        "If there are no results, say clearly that no matching "
        "movies were found in the database."
    )


# ============================================================
# BUILD CONTEXT
# ============================================================

def build_context(results):

    context = ""

    for r in results:

        context += (
            f"- {r['document']}\n"
            f"  [DEBUG: matched {r.get('matches', '?')} "
            f"search conditions"
        )

        if "matched_terms" in r:

            context += (
                f": {', '.join(r['matched_terms'])}"
            )

        context += "]\n"

    return context


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    print("experiment 6 now running")

    # --------------------------------------------------------
    # Start LLM
    # --------------------------------------------------------

    start_llm()

    # --------------------------------------------------------
    # Database information
    # --------------------------------------------------------

    print(
        "no-vector store holds",
        count_documents(),
        "documents"
    )


    # ========================================================
    # INTERACTIVE INPUT
    #
    # This while loop is ONLY the command-line interface.
    #
    # There is no agentic loop.
    #
    # Each user question runs:
    #
    # User input
    #     ↓
    # LLM rewrite
    #     ↓
    # Database search
    #     ↓
    # LLM answer
    #
    # exactly once.
    # ========================================================

    while True:

        user_query = input(
            "\nsearch (empty to stop): "
        )

        if user_query == "":
            break


        # ====================================================
        # STEP 1 - USER INPUT
        # ====================================================

        print("\n" + "=" * 70)
        print("STEP 1 - USER INPUT")
        print("=" * 70)

        print(user_query)


        # ====================================================
        # STEP 2 - LLM REWRITE
        # ====================================================

        print("\n" + "=" * 70)
        print("STEP 2 - LLM REWRITE")
        print("=" * 70)

        print("rewriting...")

        llm_rewrite = ask_llm(
            system_prompt=rewrite_search_prompt(),
            user_input=user_query,
            think_effort=False
        )

        llm_rewrite = llm_rewrite.strip()

        print("[REWRITE]")
        print(llm_rewrite)


        # ====================================================
        # STEP 3 - DATABASE SEARCH
        # ====================================================

        print("\n" + "=" * 70)
        print("STEP 3 - DATABASE SEARCH")
        print("=" * 70)

        print(
            f"Search query: {llm_rewrite}"
        )

        print(
            "per_term_limit: 50"
        )

        print(
            "max_results: 20"
        )

        results = search_multi(
            llm_rewrite,
            per_term_limit=50,
            max_results=20
        )


        # ====================================================
        # STEP 4 - RETRIEVED DATABASE RESULTS
        # ====================================================

        print("\n" + "=" * 70)
        print("STEP 4 - RETRIEVED DATABASE RESULTS")
        print("=" * 70)

        if not results:

            print("NO RESULTS FOUND")

        else:

            for i, r in enumerate(
                results,
                1
            ):

                title = (
                    r["document"]
                    .split(". ", 1)[0]
                )

                print(
                    f"{i:02d}. {title}"
                    f" | matches={r.get('matches', '?')}"
                )

                if "matched_terms" in r:

                    print(
                        f"    matched terms: "
                        f"{', '.join(r['matched_terms'])}"
                    )


        # ====================================================
        # STEP 5 - CONTEXT SENT TO ANSWERING LLM
        # ====================================================

        movie_context = build_context(
            results
        )

        print("\n" + "=" * 70)
        print("STEP 5 - CONTEXT SENT TO ANSWERING LLM")
        print("=" * 70)

        print(movie_context)


        # ====================================================
        # STEP 6 - FINAL LLM ANSWER
        # ====================================================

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


        # ====================================================
        # PIPELINE SUMMARY
        # ====================================================

        print("\n" + "=" * 70)
        print("PIPELINE SUMMARY")
        print("=" * 70)

        print(
            f"User input : {user_query}"
        )

        print(
            f"Rewrite    : {llm_rewrite}"
        )

        print(
            f"DB results : {len(results)}"
        )

        print("=" * 70)