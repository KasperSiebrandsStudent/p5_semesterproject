"""Rank-based fusion helpers for retrieval branches."""

from collections import defaultdict
import re

from config import load_yaml

FUSION_CONFIG = load_yaml("fusion.yaml")
MODE_WEIGHTS = FUSION_CONFIG["mode_weights"]
LIVE_MODE = "live"
DEFAULT_MODE = "default"


def search_mode(query, filters):
    """Name the kind of search: the first field in mode_weights that is filled.

    query is the router's free-text search and counts as the field "query".
    """
    filled = {key for key, value in (filters or {}).items() if value}
    if query:
        filled.add("query")
    for mode in MODE_WEIGHTS:
        if mode in filled:
            return mode
    return DEFAULT_MODE


def mode_weights(mode):
    """Return {"bm25": w, "dense": w} for a search mode from config/fusion.yaml."""
    weights = MODE_WEIGHTS.get(mode) or MODE_WEIGHTS[DEFAULT_MODE]
    return {
        "bm25": float(weights.get("bm25", 1.0)),
        "dense": float(weights.get("dense", 1.0)),
    }


def title_matches_query(movie, query):
    """Return whether the query explicitly contains the full programme title."""
    title = " ".join(re.findall(r"\w+", str(movie.get("title") or "").casefold()))
    query_text = " ".join(re.findall(r"\w+", str(query or "").casefold()))
    return bool(title and re.search(rf"(?<!\w){re.escape(title)}(?!\w)", query_text))


def reciprocal_rank_fusion(*ranked_lists, k=60, limit=None, weights=None, query=None):
    """Fuse ranked ``(score, movie)`` lists without comparing score scales.

    weights gives one multiplier per list (default 1.0 each), so a list with
    weight w adds w / (k + rank) for every programme in it.
    """
    if weights is None:
        weights = [1.0] * len(ranked_lists)
    if len(weights) != len(ranked_lists):
        raise ValueError("Give one weight per ranked list")

    scores = defaultdict(float)
    movies = {}

    for ranked, weight in zip(ranked_lists, weights):
        seen = set()

        # Iterate over the ranked list and update scores based on rank
        for rank, (_, movie) in enumerate(ranked, start=1):
            key = movie.get("uid") or movie.get("id")

            # If a movie does not have a 'uid' or 'id', raise an error
            if key is None:
                raise ValueError("Every movie must have a 'uid' or 'id'")

            if key in seen:
                continue

            seen.add(key)
            scores[key] += weight / (k + rank)
            movies[key] = movie


    # An explicitly requested full title takes precedence; otherwise preserve RRF.
    fused = sorted(
        ((score, movies[key]) for key, score in scores.items()),
        key=lambda item: (
            -int(title_matches_query(item[1], query)),
            -item[0],
            str(item[1].get("uid") or item[1].get("id") or ""),
        ),
    )

    return fused if limit is None else fused[:limit]


__all__ = [
    "DEFAULT_MODE",
    "LIVE_MODE",
    "mode_weights",
    "reciprocal_rank_fusion",
    "search_mode",
    "title_matches_query",
]
