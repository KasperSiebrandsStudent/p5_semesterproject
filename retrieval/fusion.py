"""Rank-based fusion helpers for retrieval branches."""

from collections import defaultdict
from config import load_yaml

DEFAULT_RRF_K = load_yaml("fusion.yaml")["rrf_k"]


def reciprocal_rank_fusion(*ranked_lists, k=None, limit=None):
    """Fuse ranked ``(score, movie)`` lists without comparing score scales."""
    k = DEFAULT_RRF_K if k is None else k
    if type(k) is not int or k < 0:
        raise ValueError("RRF k must be a nonnegative integer")
    scores = defaultdict(float)
    movies = {}

    for ranked in ranked_lists:
        seen = set()

        # Iterate over the ranked list and update scores based on rank
        for rank, (_, movie) in enumerate(ranked, start=1):
            key = movie.get("uid")
            if key is None or (isinstance(key, str) and not key.strip()):
                key = movie.get("id")
            if not ((isinstance(key, str) and key.strip()) or type(key) is int):
                raise ValueError("Every movie must have a nonempty 'uid' or 'id'")

            if key in seen:
                continue

            seen.add(key)
            scores[key] += 1.0 / (k + rank)
            movies[key] = movie


    # Sort by score descending, then by uid ascending for tie-breaking
    fused = sorted(
        ((score, movies[key]) for key, score in scores.items()),
        key=lambda item: (
            -item[0],
            str(item[1].get("uid") if item[1].get("uid") is not None and str(item[1].get("uid")).strip() else item[1].get("id")),
        ),
    )

    return fused if limit is None else fused[:limit]


__all__ = ["reciprocal_rank_fusion"]