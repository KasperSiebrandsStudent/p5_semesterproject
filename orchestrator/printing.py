"""Printing helpers for the search plan and results."""

import json

from models.query_builder import matches


def split_search(filled):
    """Split (spec, value) pairs into BM25 text and typed filters."""
    text = " ".join(
        value for spec, value in filled
        if spec.get("mode") == "search"
    )

    filters = [
        (spec, value)
        for spec, value in filled
        if spec.get("mode") != "search"
    ]

    return text, filters


def print_search_plan(filled, bm25_search):
    """Print, per source, how the search narrows the rows.

    text_query: one BM25 query evaluated against every indexed BM25 field.
    bm25_fields:          each indexed field, its weight, and rows it matched.
    rows_with_text_match: rows matching the text query in any field.
    filters:              each typed check, and how many rows it keeps on its own.
    rows_after_all:       rows that match the text AND pass every filter.
    """
    text, filters = split_search(filled)

    structured_fields = [
        {
            "field": spec.get("field") or spec.tag,
            "mode": spec.get("mode"),
            "value": value,
        }
        for spec, value in filters
    ]

    plan = {
        "interpreted_search": {
            "query": text or None,
            "fields": structured_fields,
        },
        "text_query": text or None,
        "text_query_scope": (
            "all BM25-indexed fields, with the per-field weights shown below"
            if text
            else None
        ),
        "retrieval_methods": (
            ["bm25", "dense_embeddings"]
            if getattr(bm25_search, "dense", False)
            else ["bm25"]
        ),
        "filters": [
            {
                "field": spec.get("field") or spec.tag,
                "mode": spec.get("mode"),
                "operation": (
                    "contains"
                    if spec.get("mode") == "contains"
                    else spec.get("mode")
                ),
                "value": value,
            }
            for spec, value in filters
        ],
        "sources": {},
    }

    for name, index in bm25_search.indexes.items():
        rows = index.movies

        info = (
            index.explain(text)
            if text
            else {"fields": {}, "rows_with_any_match": 0}
        )

        text_rows = (
            [movie for _, movie in index.search(text, limit=len(rows))]
            if text
            else rows
        )

        after_all = sum(
            1
            for movie in text_rows
            if all(matches(movie, spec, value) for spec, value in filters)
        )

        filter_counts = [
            {
                "field": spec.get("field") or spec.tag,
                "rows_kept_alone": sum(
                    1 for movie in rows if matches(movie, spec, value)
                ),
            }
            for spec, value in filters
        ]

        plan["sources"][name] = {
            "rows": len(rows),
            "bm25_fields": info["fields"],
            "rows_with_text_match": (
                info["rows_with_any_match"] if text else None
            ),
            "filter_counts": filter_counts,
            "rows_after_all": after_all,
        }

    print("\n--- SEARCH PLAN ---")
    print(json.dumps(plan, indent=2, ensure_ascii=False))


def print_search_results(per_source):
    """Print the top hits from each source as readable JSON."""
    results = {
        source: [
            {
                "rank": rank,
                "uid": movie["uid"],
                "title": movie["title"],
                "year": (movie.get("releaseDate") or "")[:4] or None,
                "score": round(score, 4),
            }
            for rank, (score, movie) in enumerate(hits, start=1)
        ]
        for source, hits in per_source.items()
    }

    print("\n--- RESULTS (top hits per source) ---")
    print(json.dumps(results, indent=2, ensure_ascii=False))
    print("-------------------------------------")