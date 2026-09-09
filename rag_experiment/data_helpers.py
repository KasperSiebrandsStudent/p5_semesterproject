from __future__ import annotations

import re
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

    con = _connect(db_path)

    try:

        cur = con.cursor()

        # pak søgeordet ind i anførselstegn, så FTS5 behandler det som en
        # ren tekst-frase i stedet for at fortolke tegn som ':' som syntaks
        safe_term = '"' + term.replace('"', '""') + '"'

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
                safe_term,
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


def search_no_vector(
    query: str,
    top_k: int = 5,
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    Simple no-vector keyword search.

    Used by Experiment 4 when running:

        python rag_experiment_4.py novector

    Searches the Chroma SQLite FTS5 index directly.
    No embeddings.
    No vector similarity.
    No agentic logic.

    Returns results in the format expected by Experiment 4:

        [
            {"embedding_id": "...", "document": "..."},
            ...
        ]
    """

    query = query.strip()

    if not query:
        return []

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
                query,
                DOC_KEY,
                top_k
            )
        )

        return [
            dict(row)
            for row in cur.fetchall()
        ]

    finally:

        con.close()

# ============================================================
# LOAD ALL DOCUMENTS
# ============================================================

def _load_all_documents(
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    Load all movie documents from SQLite.

    This is NOT vector retrieval.

    Structured filters operate directly on the stored movie
    documents.
    """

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
            """,
            (DOC_KEY,)
        )

        return [
            dict(row)
            for row in cur.fetchall()
        ]

    finally:

        con.close()


# ============================================================
# FIELD EXTRACTION
# ============================================================

def _get_field(
    document: str,
    field_name: str,
    next_fields: list[str]
) -> str:

    """
    Extract a structured field from a movie document.

    Example:

        Genres: Drama, Romance.
        Cast: Tom Hanks, Meg Ryan.
        Director: Nora Ephron.

    """

    if field_name not in document:
        return ""

    value = document.split(
        field_name,
        1
    )[1]

    for next_field in next_fields:

        if next_field in value:

            value = value.split(
                next_field,
                1
            )[0]

    return value.strip()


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

    Example:

        cast: Leonardo DiCaprio

    Only the Cast field is checked.
    """

    name = name.strip()

    if not name:
        return []

    documents = _load_all_documents(db_path)

    results = []

    for document_row in documents:

        document = document_row["document"]

        cast_part = _get_field(
            document,
            "Cast:",
            ["Director:"]
        )

        if name.lower() in cast_part.lower():

            results.append(
                document_row
            )

            if len(results) >= limit:
                break

    return results


# ============================================================
# GENRE SEARCH
# ============================================================

def search_by_genre(
    genre: str,
    limit: int = 20,
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    Search specifically inside the Genres field.
    """

    genre = genre.strip()

    if not genre:
        return []

    documents = _load_all_documents(db_path)

    results = []

    for document_row in documents:

        document = document_row["document"]

        genres_part = _get_field(
            document,
            "Genres:",
            ["Cast:"]
        )

        genres = [
            g.strip().lower()
            for g in genres_part.rstrip(".").split(",")
        ]

        if genre.lower() in genres:

            results.append(
                document_row
            )

            if len(results) >= limit:
                break

    return results


# ============================================================
# DIRECTOR SEARCH
# ============================================================

def search_by_director(
    director: str,
    limit: int = 20,
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    Search specifically inside the Director field.
    """

    director = director.strip()

    if not director:
        return []

    documents = _load_all_documents(db_path)

    results = []

    for document_row in documents:

        document = document_row["document"]

        director_part = _get_field(
            document,
            "Director:",
            [
                "Keywords:",
                "Release date:",
                "Average rating:"
            ]
        )

        if director.lower() in director_part.lower():

            results.append(
                document_row
            )

            if len(results) >= limit:
                break

    return results


# ============================================================
# RELEASE YEAR EXTRACTION
# ============================================================

def _extract_release_year(
    document: str
) -> int | None:

    """
    Extract release year from:

        Release date: 1997-04-04.
    """

    match = re.search(
        r"Release date:\s*(\d{4})-\d{2}-\d{2}",
        document
    )

    if not match:
        return None

    return int(
        match.group(1)
    )


# ============================================================
# RELEASE DATE EXTRACTION
# ============================================================

def _extract_release_date(
    document: str
) -> str:

    """
    Extract the full release date.

    Returns YYYY-MM-DD or an empty string.
    """

    match = re.search(
        r"Release date:\s*(\d{4}-\d{2}-\d{2})",
        document
    )

    if not match:
        return ""

    return match.group(1)


# ============================================================
# RATING EXTRACTION
# ============================================================

def _extract_rating(
    document: str
) -> float | None:

    """
    Extract average rating from:

        Average rating: 4.3/5 from 36679 ratings.
    """

    match = re.search(
        r"Average rating:\s*([0-9]+(?:\.[0-9]+)?)/5",
        document
    )

    if not match:
        return None

    return float(
        match.group(1)
    )


# ============================================================
# YEAR SEARCH
# ============================================================

def search_by_year(
    year_query: str,
    limit: int = 20,
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    Search by release year.

    Supported:

        1950
        1950s
        1990s
    """

    year_query = year_query.strip().lower()

    if not year_query:
        return []

    start_year = None
    end_year = None

    decade_match = re.fullmatch(
        r"(\d{4})s",
        year_query
    )

    if decade_match:

        start_year = int(
            decade_match.group(1)
        )

        end_year = start_year + 9

    elif re.fullmatch(
        r"\d{4}",
        year_query
    ):

        start_year = int(
            year_query
        )

        end_year = start_year

    else:

        return []


    documents = _load_all_documents(
        db_path
    )

    results = []

    for document_row in documents:

        year = _extract_release_year(
            document_row["document"]
        )

        if year is None:
            continue

        if (
            start_year
            <= year
            <= end_year
        ):

            results.append(
                document_row
            )

            if len(results) >= limit:
                break

    return results


# ============================================================
# RATING SEARCH
# ============================================================

def search_by_rating(
    rating_query: str,
    limit: int = 20,
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    Numeric rating search.

    Supported:

        >=4
        >4
        =4
        <=3
        <3
    """

    rating_query = rating_query.strip()

    match = re.fullmatch(
        r"(>=|<=|>|<|=)?\s*"
        r"([0-9]+(?:\.[0-9]+)?)",
        rating_query
    )

    if not match:
        return []

    operator = (
        match.group(1)
        or "="
    )

    target = float(
        match.group(2)
    )


    documents = _load_all_documents(
        db_path
    )

    results = []

    for document_row in documents:

        rating = _extract_rating(
            document_row["document"]
        )

        if rating is None:
            continue


        matches = False

        if operator == ">=":
            matches = rating >= target

        elif operator == "<=":
            matches = rating <= target

        elif operator == ">":
            matches = rating > target

        elif operator == "<":
            matches = rating < target

        elif operator == "=":
            matches = rating == target


        if matches:

            results.append(
                document_row
            )

            if len(results) >= limit:
                break

    return results


# ============================================================
# SORT DOCUMENTS
# ============================================================

def _sort_documents(
    documents: list[dict],
    sort_mode: str
) -> list[dict]:

    """
    Sort retrieved documents.

    Supported:

        rating_desc
        rating_asc
        year_desc
        year_asc
        title_asc
        title_desc
    """

    if not documents:
        return documents


    sort_mode = sort_mode.lower().strip()


    # --------------------------------------------------------
    # Rating
    # --------------------------------------------------------

    if sort_mode == "rating_desc":

        return sorted(
            documents,
            key=lambda r: (
                _extract_rating(r["document"])
                if _extract_rating(r["document"]) is not None
                else -1
            ),
            reverse=True
        )


    if sort_mode == "rating_asc":

        return sorted(
            documents,
            key=lambda r: (
                _extract_rating(r["document"])
                if _extract_rating(r["document"]) is not None
                else 999
            )
        )


    # --------------------------------------------------------
    # Release year
    # --------------------------------------------------------

    if sort_mode == "year_desc":

        return sorted(
            documents,
            key=lambda r: (
                _extract_release_year(r["document"])
                if _extract_release_year(r["document"]) is not None
                else -1
            ),
            reverse=True
        )


    if sort_mode == "year_asc":

        return sorted(
            documents,
            key=lambda r: (
                _extract_release_year(r["document"])
                if _extract_release_year(r["document"]) is not None
                else 9999
            )
        )


    # --------------------------------------------------------
    # Title
    # --------------------------------------------------------

    def get_title(row):

        return (
            row["document"]
            .split(". ", 1)[0]
            .lower()
        )


    if sort_mode == "title_asc":

        return sorted(
            documents,
            key=get_title
        )


    if sort_mode == "title_desc":

        return sorted(
            documents,
            key=get_title,
            reverse=True
        )


    # --------------------------------------------------------
    # Unknown sort
    # --------------------------------------------------------

    return documents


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
# PARSE STRUCTURED QUERY
# ============================================================

def _parse_structured_query(
    query: str
) -> dict:

    """
    Parse structured LLM queries.

    Examples:

        cast: Leonardo DiCaprio

        genre: Romance

        year: 1990s genre: Comedy

        genre: Drama rating: >=4

        cast: Leonardo DiCaprio sort: rating_desc limit: 1
    """

    fields = {}

    field_names = [
        "cast",
        "genre",
        "director",
        "year",
        "rating",
        "sort",
        "limit"
    ]

    pattern = (
        r"(cast|genre|director|year|rating|sort|limit):\s*"
        r"(.*?)(?=\s+"
        r"(?:cast|genre|director|year|rating|sort|limit):|$)"
    )

    matches = re.findall(
        pattern,
        query,
        flags=re.IGNORECASE
    )

    for field, value in matches:

        fields[field.lower()] = value.strip()

    return fields


# ============================================================
# STRUCTURED SEARCH
# ============================================================

def _structured_search(
    fields: dict,
    max_results: int,
    db_path: Path | str
) -> list[dict]:

    """
    Apply structured filters.

    All filters must match.

    Sorting is applied AFTER filtering.
    """

    documents = _load_all_documents(
        db_path
    )

    results = []


    # ========================================================
    # FILTER DOCUMENTS
    # ========================================================

    for document_row in documents:

        document = document_row["document"]

        matches_all = True


        # ====================================================
        # GENRE
        # ====================================================

        if "genre" in fields:

            genre = fields["genre"]

            genres_part = _get_field(
                document,
                "Genres:",
                ["Cast:"]
            )

            genres = [
                g.strip().lower()
                for g in genres_part.rstrip(".").split(",")
            ]

            requested_genres = [
                g.strip().lower()
                for g in re.split(
                    r",|\+",
                    genre
                )
                if g.strip()
            ]

            for requested_genre in requested_genres:

                if requested_genre not in genres:

                    matches_all = False
                    break


        # ====================================================
        # CAST
        # ====================================================

        if (
            matches_all
            and "cast" in fields
        ):

            cast = fields["cast"]

            cast_part = _get_field(
                document,
                "Cast:",
                ["Director:"]
            )

            requested_cast = [
                c.strip().lower()
                for c in re.split(
                    r"\+",
                    cast
                )
                if c.strip()
            ]

            for actor in requested_cast:

                if actor not in cast_part.lower():

                    matches_all = False
                    break


        # ====================================================
        # DIRECTOR
        # ====================================================

        if (
            matches_all
            and "director" in fields
        ):

            director = fields["director"]

            director_part = _get_field(
                document,
                "Director:",
                [
                    "Keywords:",
                    "Release date:",
                    "Average rating:"
                ]
            )

            if director.lower() not in director_part.lower():

                matches_all = False


        # ====================================================
        # YEAR
        # ====================================================

        if (
            matches_all
            and "year" in fields
        ):

            year_query = fields["year"]

            release_year = _extract_release_year(
                document
            )

            if release_year is None:

                matches_all = False

            else:

                decade_match = re.fullmatch(
                    r"(\d{4})s",
                    year_query.lower()
                )

                exact_match = re.fullmatch(
                    r"\d{4}",
                    year_query
                )

                if decade_match:

                    start_year = int(
                        decade_match.group(1)
                    )

                    end_year = (
                        start_year + 9
                    )

                    if not (
                        start_year
                        <= release_year
                        <= end_year
                    ):

                        matches_all = False

                elif exact_match:

                    if (
                        release_year
                        != int(year_query)
                    ):

                        matches_all = False

                else:

                    matches_all = False


        # ====================================================
        # RATING
        # ====================================================

        if (
            matches_all
            and "rating" in fields
        ):

            rating_query = fields["rating"]

            rating_match = re.fullmatch(
                r"(>=|<=|>|<|=)?\s*"
                r"([0-9]+(?:\.[0-9]+)?)",
                rating_query
            )

            rating = _extract_rating(
                document
            )

            if (
                not rating_match
                or rating is None
            ):

                matches_all = False

            else:

                operator = (
                    rating_match.group(1)
                    or "="
                )

                target = float(
                    rating_match.group(2)
                )


                if operator == ">=":

                    matches_all = (
                        rating >= target
                    )

                elif operator == "<=":

                    matches_all = (
                        rating <= target
                    )

                elif operator == ">":

                    matches_all = (
                        rating > target
                    )

                elif operator == "<":

                    matches_all = (
                        rating < target
                    )

                elif operator == "=":

                    matches_all = (
                        rating == target
                    )


        # ====================================================
        # ADD MATCH
        # ====================================================

        if matches_all:

            results.append(
                document_row
            )


    # ========================================================
    # SORT
    # ========================================================

    if "sort" in fields:

        results = _sort_documents(
            results,
            fields["sort"]
        )


    # ========================================================
    # RESULT LIMIT
    # ========================================================

    result_limit = max_results

    if "limit" in fields:

        try:

            requested_limit = int(
                fields["limit"]
            )

            if requested_limit > 0:

                result_limit = min(
                    requested_limit,
                    max_results
                )

        except ValueError:

            pass


    return results[:result_limit]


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
    No-vector retrieval.

    Structured fields:

        cast:
        genre:
        director:
        year:
        rating:

    Ranking:

        sort: rating_desc
        sort: rating_asc
        sort: year_desc
        sort: year_asc
        sort: title_asc
        sort: title_desc

    Result count:

        limit: 1
        limit: 5

    Multiple structured filters use AND.

    Normal queries use SQLite FTS5 keyword search.
    """

    query = query.strip()

    if not query:
        return []


    # ========================================================
    # STRUCTURED QUERY
    # ========================================================

    structured_fields = _parse_structured_query(
        query
    )

    if structured_fields:

        results = _structured_search(
            structured_fields,
            max_results,
            db_path
        )

        matches = len(
            [
                field
                for field in structured_fields
                if field not in {
                    "sort",
                    "limit"
                }
            ]
        )

        matched_terms = []

        for field, value in structured_fields.items():

            matched_terms.append(
                f"{field}:{value}"
            )


        return [
            {
                "embedding_id": r["embedding_id"],
                "document": r["document"],
                "matches": matches,
                "matched_terms": matched_terms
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

# ============================================================
# NO-VECTOR ALIAS (bruges af rag_experiment_4.py's agent)
# ============================================================

def search_no_vector(
    query: str,
    top_k: int = 10,
    db_path: Path | str = DB_PATH
) -> list[dict]:

    """
    Alias for search_multi(), med parameternavnet 'top_k' i stedet for
    'max_results' - det er det navn, rag_experiment_4.py kalder med.
    """

    return search_multi(
        query,
        max_results=top_k,
        db_path=db_path
    )