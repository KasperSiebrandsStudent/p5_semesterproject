"""Rank-based fusion helpers for retrieval branches."""

from collections import defaultdict


def reciprocal_rank_fusion(*ranked_lists, k=60, limit=None):
    """Fuse ranked ``(score, movie)`` lists without comparing score scales."""
    scores = defaultdict(float)
    movies = {}

    for ranked in ranked_lists:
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
            scores[key] += 1.0 / (k + rank)
            movies[key] = movie


    # Sort by score descending, then by uid ascending for tie-breaking
    fused = sorted(
        ((score, movies[key]) for key, score in scores.items()),
        key=lambda item: (
            -item[0],
            str(item[1].get("uid") or item[1].get("id") or ""),
        ),
    )

    return fused if limit is None else fused[:limit]


__all__ = ["reciprocal_rank_fusion"]