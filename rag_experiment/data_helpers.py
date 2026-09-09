from __future__ import annotations

import sqlite3
from pathlib import Path


# ============================================================
# DATABASE CONFIG
# ============================================================

DB_PATH = Path(__file__).parent / "chroma_db" / "chroma.sqlite3"

DOC_KEY = "chroma:document"


# ============================================================
# DATABASE CONNECTION
# ============================================================

def _connect(
    db_path: Path | str = DB_PATH
) -> sqlite3.Connection:

    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row

    return con


# ============================================================
# DOCUMENT COUNT
# ============================================================

def count_documents(
    db_path: Path | str = DB_PATH
) -> int:

    """
    Return the total number of documents in the database.
    """

    con = _connect(db_path)

    try:

        cur = con.cursor()

        cur.execute(
            """
            SELECT COUNT(*) AS n
            FROM embeddings
            """
        )

        return cur.fetchone()["n"]

    finally:

        con.close()


# ============================================================
# BASIC KEYWORD SEARCH
# ============================================================

def keyword_search(
    term: str,
    limit: int = 10,
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    Plain keyword search over the stored movie documents.

    Uses Chroma's SQLite FTS5 index.

    No embeddings.
    No vector search.
    """

    con = _connect(db_path)

    try:

        cur = con.cursor()

        cur.execute(
            """
            SELECT
                e.embedding_id,
                em.string_value AS document
            FROM embedding_fulltext_search fts
            JOIN embedding_metadata em
                ON em.id = fts.rowid
            JOIN embeddings e
                ON e.id = fts.rowid
            WHERE fts.embedding_fulltext_search MATCH ?
              AND em.key = ?
            LIMIT ?
            """,
            (
                term,
                DOC_KEY,
                limit
            )
        )

        return [
            dict(row)
            for row in cur.fetchall()
        ]

    finally:

        con.close()


# ============================================================
# CAST SEARCH
# ============================================================

def search_by_cast(
    name: str,
    limit: int = 20,
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    Search specifically inside the Cast field.

    This avoids false matches such as:

        Leonardo Cimino
        Leonardo da Vinci

    when searching for:

        Leonardo DiCaprio
    """

    name = name.strip()

    if not name:
        return []

    con = _connect(db_path)

    try:

        cur = con.cursor()

        cur.execute(
            """
            SELECT
                e.embedding_id,
                em.string_value AS document
            FROM embeddings e
            JOIN embedding_metadata em
                ON em.id = e.id
            WHERE em.key = ?
              AND instr(
                    lower(em.string_value),
                    lower(?)
                  ) > 0
            """,
            (
                DOC_KEY,
                name
            )
        )

        results = []

        for row in cur.fetchall():

            document = row["document"]

            # ------------------------------------------------
            # Make sure the document contains a Cast field
            # ------------------------------------------------

            if "Cast:" not in document:
                continue

            cast_part = document.split(
                "Cast:",
                1
            )[1]

            # ------------------------------------------------
            # Cast ends before Director
            # ------------------------------------------------

            if "Director:" in cast_part:

                cast_part = cast_part.split(
                    "Director:",
                    1
                )[0]

            # ------------------------------------------------
            # Check the actual Cast field
            # ------------------------------------------------

            if name.lower() in cast_part.lower():

                results.append(
                    dict(row)
                )

                if len(results) >= limit:
                    break

        return results

    finally:

        con.close()


# ============================================================
# STOPWORDS
# ============================================================

STOPWORDS = {
    "a",
    "an",
    "and",
    "the",
    "of",
    "in",
    "on",
    "at",
    "for",
    "to",
    "is",
    "are",
    "with",
    "movie",
    "movies",
    "film",
    "films",
}


# ============================================================
# MULTI SEARCH
# ============================================================

def search_multi(
    query: str,
    per_term_limit: int = 5,
    max_results: int = 10,
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    No-vector multi-search retriever.

    Supports:

        cast: Person Name

    Normal queries are split into individual keywords and
    searched separately. Results are then merged and ranked
    by the number of matching terms.
    """

    query = query.strip()

    if not query:
        return []


    # ========================================================
    # CAST SEARCH
    # ========================================================

    if query.lower().startswith("cast:"):

        cast_name = query.split(
            ":",
            1
        )[1].strip()

        if not cast_name:
            return []

        results = search_by_cast(
            cast_name,
            limit=max_results,
            db_path=db_path
        )

        return [
            {
                "embedding_id": r["embedding_id"],
                "document": r["document"],
                "matches": 1,
                "matched_terms": [
                    f"cast:{cast_name}"
                ]
            }
            for r in results
        ]


    # ========================================================
    # NORMAL MULTI-TERM SEARCH
    # ========================================================

    terms = [
        t.strip(".,!?").lower()
        for t in query.split()
    ]

    terms = [
        t
        for t in terms
        if (
            len(t) > 2
            and t not in STOPWORDS
        )
    ]

    if not terms:
        terms = [query]


    scores: dict[str, int] = {}
    docs: dict[str, str] = {}
    matched_terms: dict[str, list[str]] = {}


    # ========================================================
    # SEARCH EACH TERM
    # ========================================================

    for term in terms:

        results = keyword_search(
            term,
            limit=per_term_limit,
            db_path=db_path
        )

        for r in results:

            eid = r["embedding_id"]

            docs[eid] = r["document"]

            scores[eid] = (
                scores.get(eid, 0)
                + 1
            )

            if eid not in matched_terms:

                matched_terms[eid] = []

            if term not in matched_terms[eid]:

                matched_terms[eid].append(term)


    # ========================================================
    # RANK RESULTS
    # ========================================================

    ranked = sorted(
        scores.items(),
        key=lambda x: x[1],
        reverse=True
    )[:max_results]


    return [
        {
            "embedding_id": eid,
            "document": docs[eid],
            "matches": score,
            "matched_terms": matched_terms.get(
                eid,
                []
            )
        }
        for eid, score in ranked
    ]