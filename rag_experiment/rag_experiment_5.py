from pathlib import Path

# ============================================================
# EXPERIMENT 5
#
# User input
#      ↓
# LLM query rewrite
#      ↓
# No-vector retrieval
#      ↓
# User preference profile
#      ↓
# Recommendation scoring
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

from recommendation import (
    load_profile,
    recommend_movies
)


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

        "CAST:\n"
        "If the user asks for a movie with an actor or actress:\n"
        "cast: Full Name\n\n"

        "If the user asks for movies containing multiple specific actors:\n"
        "cast: Actor One + Actor Two\n\n"

        "GENRE:\n"
        "If the user explicitly requests a genre:\n"
        "genre: GenreName\n\n"

        "If multiple genres are explicitly required:\n"
        "genre: Genre One + Genre Two\n\n"

        "DIRECTOR:\n"
        "If the user asks for a movie directed by someone:\n"
        "director: Full Name\n\n"

        "YEAR:\n"
        "The year field refers to the movie's RELEASE YEAR.\n\n"

        "For a specific year:\n"
        "year: 1999\n\n"

        "For a decade:\n"
        "year: 1990s\n\n"

        "IMPORTANT:\n"
        "Do not use year: for a year merely mentioned in the plot.\n\n"

        "RATING FILTERS:\n"
        "above 4 -> rating: >4\n"
        "at least 4 -> rating: >=4\n"
        "below 3 -> rating: <3\n"
        "at most 3 -> rating: <=3\n"
        "exactly 4 -> rating: =4\n\n"

        "RANKING:\n"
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

        "Output ONLY the search query."
    )


# ============================================================
# MOVIE ANSWER PROMPT
# ============================================================

def movie_assistant_prompt():

    return (

        "You are a movie recommendation assistant.\n\n"

        "You are given a user's request and a recommendation system "
        "output. The recommendation system has already ranked the "
        "retrieved movies using the user's preference profile.\n\n"

        "Use ONLY information explicitly present in "
        "'Recommended movies'.\n\n"

        "IMPORTANT RECOMMENDATION RULES:\n"

        "- The order in 'Recommended movies' is authoritative.\n"

        "- Do NOT rerank the recommended movies.\n"

        "- Do NOT replace a recommended movie with a movie from the "
        "database that is not in 'Recommended movies'.\n"

        "- Do NOT choose a different movie because you personally "
        "think it is a better recommendation.\n"

        "- The first movie is the highest-ranked recommendation.\n"

        "- A higher recommendation score means a stronger match "
        "with the user preference profile, but do not expose the "
        "score unless the user asks for it.\n\n"

        "FACTUAL RULES:\n"

        "- Never invent a movie that is not in 'Recommended movies'.\n"

        "- Never invent plot details, characters, animals, "
        "relationships, events or other facts.\n"

        "- Do not assume something is true just because it is "
        "likely true in the real movie.\n"

        "- If the provided information is insufficient to explain "
        "why a movie matches, say so.\n"

        "- Base your understanding of the request ONLY on User input.\n"

        "- The rewritten query is an internal search representation.\n"

        "- Never quote or attribute the rewritten query to the user.\n\n"

        "FIELD RULES:\n"

        "- Genre claims must come from the Genres field.\n"

        "- Actor claims must come from the Cast field.\n"

        "- Director claims must come from the Director field.\n"

        "- Release-year claims must come from Release date.\n"

        "- Rating claims must come from Average rating.\n\n"

        "ANSWER:\n"

        "If one or more recommended movies clearly fit, list the best "
        "matches in the SAME ORDER as provided and explain why they fit "
        "using only facts explicitly present in 'Recommended movies'.\n\n"

        "If there are no recommended movies, say clearly that no matching "
        "movies were found in the database."
    )


# ============================================================
# BUILD RECOMMENDATION CONTEXT
# ============================================================

def build_recommendation_context(
    results: list[dict]
) -> str:

    context = ""

    for i, result in enumerate(
        results,
        1
    ):

        context += (
            f"{i}. {result['document']}\n"
        )

        context += (
            f"   recommendation score: "
            f"{result['recommendation_score']:.3f}\n"
        )

    return context


# ============================================================
# PRINT PROFILE
# ============================================================

def print_profile(
    profile: dict
):

    print("\n" + "=" * 70)
    print("USER PROFILE")
    print("=" * 70)

    print("\nGenres:")

    for genre, weight in profile.get(
        "genres",
        {}
    ).items():

        if weight != 0:

            print(
                f"  {genre}: {float(weight):+.1f}"
            )

    print("\nActors:")

    for actor, weight in profile.get(
        "actors",
        {}
    ).items():

        print(
            f"  {actor}: {float(weight):+.1f}"
        )

    print("\nDirectors:")

    for director, weight in profile.get(
        "directors",
        {}
    ).items():

        print(
            f"  {director}: {float(weight):+.1f}"
        )

    print("\nKeywords:")

    for keyword, weight in profile.get(
        "keywords",
        {}
    ).items():

        print(
            f"  {keyword}: {float(weight):+.1f}"
        )

    print("\nPreferred decades:")

    for decade, weight in profile.get(
        "preferred_decades",
        {}
    ).items():

        print(
            f"  {decade}: {float(weight):+.1f}"
        )

    print(
        "\nMinimum rating:",
        profile.get(
            "minimum_rating",
            0.0
        )
    )


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    print("experiment 5 now running")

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

    # --------------------------------------------------------
    # Load user profile
    # --------------------------------------------------------

    profile = load_profile()

    print(
        "profile:",
        "loaded"
    )

    print(
        "profile file:",
        "user_profile.json"
    )

    print_profile(
        profile
    )

    # ========================================================
    # INTERACTIVE INPUT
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

        print(
            user_query
        )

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
        print(
            llm_rewrite
        )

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
            "max_results: 50"
        )

        results = search_multi(
            llm_rewrite,
            per_term_limit=50,
            max_results=50
        )

        # ====================================================
        # STEP 4 - RETRIEVED DATABASE RESULTS
        # ====================================================

        print("\n" + "=" * 70)
        print("STEP 4 - RETRIEVED DATABASE RESULTS")
        print("=" * 70)

        if not results:

            print(
                "NO RESULTS FOUND"
            )

        else:

            for i, result in enumerate(
                results,
                1
            ):

                title = (
                    result["document"]
                    .split(". ", 1)[0]
                )

                print(
                    f"{i:02d}. {title}"
                    f" | matches="
                    f"{result.get('matches', '?')}"
                )

                if "matched_terms" in result:

                    print(
                        f"    matched terms: "
                        f"{', '.join(result['matched_terms'])}"
                    )

        # ====================================================
        # STEP 5 - RECOMMENDATION SCORING
        # ====================================================

        print("\n" + "=" * 70)
        print("STEP 5 - RECOMMENDATION SCORING")
        print("=" * 70)

        recommended = recommend_movies(
            results,
            profile,
            limit=10
        )

        if not recommended:

            print(
                "NO RECOMMENDATIONS"
            )

        else:

            for i, result in enumerate(
                recommended,
                1
            ):

                title = (
                    result["document"]
                    .split(". ", 1)[0]
                )

                print(
                    f"{i:02d}. {title}"
                    f" | score="
                    f"{result['recommendation_score']:.3f}"
                )

                breakdown = result[
                    "score_breakdown"
                ]

                active_scores = [
                    f"{key}={value:+.2f}"
                    for key, value in breakdown.items()
                    if value != 0
                ]

                if active_scores:

                    print(
                        "    "
                        + ", ".join(
                            active_scores
                        )
                    )

        # ====================================================
        # STEP 6 - CONTEXT
        # ====================================================

        # IMPORTANT:
        # Only the final recommended movies are sent to the
        # answering LLM. The raw 50 database results are NOT
        # included, so the LLM cannot override the ranking by
        # selecting an irrelevant candidate.

        recommendation_context = (
            build_recommendation_context(
                recommended
            )
        )

        print("\n" + "=" * 70)
        print("STEP 6 - CONTEXT SENT TO ANSWERING LLM")
        print("=" * 70)

        print(
            "\n[RECOMMENDED MOVIES]"
        )

        print(
            recommendation_context
        )

        # ====================================================
        # STEP 7 - FINAL LLM ANSWER
        # ====================================================

        print("\n" + "=" * 70)
        print("STEP 7 - FINAL LLM ANSWER")
        print("=" * 70)

        llm_response = ask_llm(
            system_prompt=movie_assistant_prompt(),
            user_input=user_query,
            llm_rewrite=llm_rewrite,
            db_output=(
                "Recommended movies:\n"
                + recommendation_context
            )
        )

        print(
            llm_response
        )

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

        print(
            f"Recommended: {len(recommended)}"
        )

        print("=" * 70)