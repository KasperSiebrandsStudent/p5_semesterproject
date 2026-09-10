from pathlib import Path
import json
import re


PROFILE_PATH = Path(__file__).parent / "user_profile.json"


# ---------------------------------------------------------
# Recommendation weights
# ---------------------------------------------------------

# Retrieval relevance should be the main factor.
# User preferences are used to personalize movies that are
# already relevant to the query.
RETRIEVAL_WEIGHT = 10.0
PROFILE_WEIGHT = 1.0


# ---------------------------------------------------------
# Default profile
# ---------------------------------------------------------

DEFAULT_PROFILE = {
    "genres": {
        "Action": 0.0,
        "Adventure": 0.0,
        "Animation": 0.0,
        "Comedy": 0.0,
        "Crime": 0.0,
        "Documentary": 0.0,
        "Drama": 0.0,
        "Family": 0.0,
        "Fantasy": 0.0,
        "Foreign": 0.0,
        "History": 0.0,
        "Horror": 0.0,
        "Music": 0.0,
        "Mystery": 0.0,
        "Romance": 0.0,
        "Science Fiction": 0.0,
        "TV Movie": 0.0,
        "Thriller": 0.0,
        "War": 0.0,
        "Western": 0.0,
    },
    "actors": {},
    "directors": {},
    "keywords": {},
    "preferred_decades": {},
    "minimum_rating": 0.0,
}


# ---------------------------------------------------------
# Profile handling
# ---------------------------------------------------------

def _copy_default_profile():
    return json.loads(json.dumps(DEFAULT_PROFILE))


def create_profile(profile_path=PROFILE_PATH):
    profile = _copy_default_profile()
    save_profile(profile, profile_path)
    return profile


def load_profile(profile_path=PROFILE_PATH):
    if not profile_path.exists():
        return create_profile(profile_path)

    with open(profile_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_profile(profile, profile_path=PROFILE_PATH):
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=4, ensure_ascii=False)


# ---------------------------------------------------------
# Extract information from movie documents
# ---------------------------------------------------------

def _get_field(document, field_name, next_fields=None):
    pattern = (
        rf"{re.escape(field_name)}:\s*(.*?)"
        rf"(?=\.\s+(?:{'|'.join(re.escape(x) for x in next_fields or [])}):|$)"
    )

    match = re.search(pattern, document, re.IGNORECASE)

    return match.group(1).strip() if match else ""


def _get_genres(document):
    genres = _get_field(
        document,
        "Genres",
        ["Cast", "Director", "Keywords", "Release date", "Average rating"],
    )

    return [
        x.strip()
        for x in genres.split(",")
        if x.strip()
    ]


def _get_cast(document):
    cast = _get_field(
        document,
        "Cast",
        ["Director", "Keywords", "Release date", "Average rating"],
    )

    return [
        x.strip()
        for x in cast.split(",")
        if x.strip()
    ]


def _get_director(document):
    return _get_field(
        document,
        "Director",
        ["Keywords", "Release date", "Average rating"],
    ).strip()


def _get_keywords(document):
    keywords = _get_field(
        document,
        "Keywords",
        ["Release date", "Average rating"],
    )

    return [
        x.strip().lower()
        for x in keywords.split(",")
        if x.strip()
    ]


def _get_year(document):
    match = re.search(
        r"Release date:\s*(\d{4})",
        document,
        re.IGNORECASE,
    )

    return int(match.group(1)) if match else None


def _get_rating(document):
    match = re.search(
        r"Average rating:\s*([\d.]+)/5",
        document,
        re.IGNORECASE,
    )

    return float(match.group(1)) if match else None


# ---------------------------------------------------------
# Profile scoring
# ---------------------------------------------------------

def score_movie(document, profile):
    """
    Calculate how well a movie matches the user's profile.

    This score only represents personalization.
    Retrieval relevance is handled separately in
    recommend_movies().
    """

    score = 0.0
    breakdown = {}

    # -------------------------
    # Genres
    # -------------------------

    genre_score = sum(
        profile.get("genres", {}).get(genre, 0.0)
        for genre in _get_genres(document)
    )

    if genre_score:
        breakdown["genres"] = genre_score

    # -------------------------
    # Actors
    # -------------------------

    actor_score = sum(
        profile.get("actors", {}).get(actor, 0.0)
        for actor in _get_cast(document)
    )

    if actor_score:
        breakdown["actors"] = actor_score

    # -------------------------
    # Director
    # -------------------------

    director = _get_director(document)

    director_score = profile.get(
        "directors",
        {}
    ).get(
        director,
        0.0,
    )

    if director_score:
        breakdown["director"] = director_score

    # -------------------------
    # Keywords
    # -------------------------

    keyword_score = 0.0

    for keyword in _get_keywords(document):
        keyword_score += profile.get(
            "keywords",
            {}
        ).get(
            keyword,
            0.0,
        )

    if keyword_score:
        breakdown["keywords"] = keyword_score

    # -------------------------
    # Preferred decade
    # -------------------------

    decade_score = 0.0

    year = _get_year(document)

    if year:
        decade = str((year // 10) * 10)

        decade_score = profile.get(
            "preferred_decades",
            {}
        ).get(
            decade,
            0.0,
        )

    if decade_score:
        breakdown["decade"] = decade_score

    # -------------------------
    # Rating
    # -------------------------

    rating_score = 0.0

    rating = _get_rating(document)

    minimum_rating = profile.get(
        "minimum_rating",
        0.0,
    )

    if rating is not None:

        if rating >= minimum_rating:
            rating_score = rating / 5.0

        else:
            rating_score = -1.0

    if rating_score:
        breakdown["rating"] = rating_score

    # -------------------------
    # Total profile score
    # -------------------------

    score = (
        genre_score
        + actor_score
        + director_score
        + keyword_score
        + decade_score
        + rating_score
    )

    return score, breakdown


# ---------------------------------------------------------
# Recommendation ranking
# ---------------------------------------------------------

def recommend_movies(results, profile, limit=5):
    """
    Rank retrieved movies using:

        retrieval relevance
        +
        user profile preference

    Retrieval relevance is intentionally weighted much higher
    than the profile so that irrelevant movies cannot easily
    outrank strong query matches.
    """

    recommendations = []

    for result in results:

        document = result["document"]

        # ---------------------------------------------
        # Retrieval relevance
        # ---------------------------------------------
        #
        # search_multi() provides "matches", which tells us
        # how many query terms matched the document.
        #
        # Example:
        #
        # 101 Dalmatians
        # matches = 2
        #
        # Reservoir Dogs
        # matches = 1
        #
        # With RETRIEVAL_WEIGHT = 10:
        #
        # 101 Dalmatians -> 20
        # Reservoir Dogs -> 10
        #
        retrieval_matches = result.get(
            "matches",
            0,
        )

        retrieval_score = (
            retrieval_matches
            * RETRIEVAL_WEIGHT
        )

        # ---------------------------------------------
        # User profile
        # ---------------------------------------------

        profile_score, profile_breakdown = score_movie(
            document,
            profile,
        )

        weighted_profile_score = (
            profile_score
            * PROFILE_WEIGHT
        )

        # ---------------------------------------------
        # Final recommendation score
        # ---------------------------------------------

        recommendation_score = (
            retrieval_score
            + weighted_profile_score
        )

        # ---------------------------------------------
        # Store result
        # ---------------------------------------------

        recommendation = dict(result)

        recommendation["recommendation_score"] = (
            recommendation_score
        )

        recommendation["retrieval_score"] = (
            retrieval_score
        )

        recommendation["profile_score"] = (
            profile_score
        )

        recommendation["score_breakdown"] = (
            profile_breakdown
        )

        recommendations.append(
            recommendation
        )

    # Highest score first
    recommendations.sort(
        key=lambda x: x["recommendation_score"],
        reverse=True,
    )

    return recommendations[:limit]