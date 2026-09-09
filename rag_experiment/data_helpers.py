from __future__ import annotations

import inspect
import random
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Optional

import pandas as pd

DB_PATH = Path(__file__).parent / "chroma_db" / "chroma.sqlite3"
DOC_KEY = "chroma:document"  # metadata key Chroma stores the raw text under

# --- Original dataset config -------------------------------------------
ORIGINAL_DATASET_PATH = Path(__file__).parent / "dataset" / "movies_metadata.csv"
ORIGINAL_ID_COLUMN = "id"


def _connect(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    return con


def _extract_title(document: str) -> str:
    """Pull the movie title out of a stored document string (text before the first '. ')."""
    return document.split(". ", 1)[0]


# 1. GROUND TRUTH - original dataset ID (NOT Chroma's embedding_id)
@lru_cache(maxsize=1)
def _load_original_dataset(
    path: Path | str = ORIGINAL_DATASET_PATH,
    id_column: str = ORIGINAL_ID_COLUMN,
) -> pd.DataFrame:
    """
    Load movies_metadata.csv, the same file dataset.py reads before merging
    with credits/keywords/ratings and embedding. The Kaggle "movies dataset"
    has some malformed rows where `id` contains junk (shifted columns) - these
    are coerced to NaN and dropped, mirroring merge_datasets() in dataset.py.
    """
    path = Path(path)
    df = pd.read_csv(path, low_memory=False)
    df[id_column] = pd.to_numeric(df[id_column], errors="coerce")
    df = df.dropna(subset=[id_column])
    df[id_column] = df[id_column].astype(int)
    return df


def search_by_original_id(
    original_id: str | int,
    id_column: str = ORIGINAL_ID_COLUMN,
    dataset_path: Path | str = ORIGINAL_DATASET_PATH,
) -> Optional[dict]:
    """
    Ground-truth lookup by the ORIGINAL dataset's own ID (the TMDB `id` from
    movies_metadata.csv). This is the ID a human/eval-set would actually
    reference - NOT Chroma's embedding_id, which is just a row-insertion
    index and doesn't correspond to anything in the source data. Reads the
    source CSV directly, independent of the vector store.
    """
    try:
        df = _load_original_dataset(dataset_path, id_column)
    except FileNotFoundError as e:
        raise FileNotFoundError(
            f"Original dataset not found at {dataset_path}. Update "
            "ORIGINAL_DATASET_PATH / ORIGINAL_ID_COLUMN at the top of "
            "data_helpers.py if your layout differs, or run download_dataset() "
            "from dataset.py first."
        ) from e

    try:
        target = int(original_id)
    except (TypeError, ValueError):
        return None

    matches = df[df[id_column] == target]
    if matches.empty:
        return None
    return matches.iloc[0].to_dict()


# 2. GROUND TRUTH - Chroma-internal embedding_id
def get_by_id(embedding_id: str, db_path: Path | str = DB_PATH) -> Optional[dict]:
    """
    Exact lookup by Chroma's internal embedding_id (insertion-order row
    number, NOT the original dataset ID - use search_by_original_id for
    that). Useful for checking what's actually indexed in the vector store.
    """
    con = _connect(db_path)
    try:
        cur = con.cursor()
        cur.execute(
            """
            SELECT e.embedding_id, em.string_value AS document
            FROM embeddings e
            JOIN embedding_metadata em ON em.id = e.id
            WHERE e.embedding_id = ? AND em.key = ?
            """,
            (embedding_id, DOC_KEY),
        )
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        con.close()


def get_by_ids(embedding_ids: list[str], db_path: Path | str = DB_PATH) -> dict[str, str]:
    """Batch version of get_by_id. Returns {embedding_id: document} for the IDs that exist."""
    if not embedding_ids:
        return {}
    con = _connect(db_path)
    try:
        cur = con.cursor()
        placeholders = ",".join("?" * len(embedding_ids))
        cur.execute(
            f"""
            SELECT e.embedding_id, em.string_value AS document
            FROM embeddings e
            JOIN embedding_metadata em ON em.id = e.id
            WHERE e.embedding_id IN ({placeholders}) AND em.key = ?
            """,
            (*embedding_ids, DOC_KEY),
        )
        return {row["embedding_id"]: row["document"] for row in cur.fetchall()}
    finally:
        con.close()


def ids_exist(embedding_ids: list[str], db_path: Path | str = DB_PATH) -> dict[str, bool]:
    """Check which of the given Chroma embedding_ids actually exist in the store."""
    if not embedding_ids:
        return {}
    con = _connect(db_path)
    try:
        cur = con.cursor()
        placeholders = ",".join("?" * len(embedding_ids))
        cur.execute(
            f"SELECT embedding_id FROM embeddings WHERE embedding_id IN ({placeholders})",
            embedding_ids,
        )
        found = {row["embedding_id"] for row in cur.fetchall()}
        return {i: (i in found) for i in embedding_ids}
    finally:
        con.close()


# 3. Title / name search
def search_by_title(name: str, limit: int = 10, db_path: Path | str = DB_PATH) -> list[dict]:
    """
    Search by movie title/name. Runs an FTS keyword match, then ranks so
    documents whose TITLE actually contains the search term come first
    (plain keyword_search can surface docs where the term only appears in
    the plot/cast/keywords, not the title).
    """
    candidates = keyword_search(name, limit=limit * 4, db_path=db_path)
    name_lower = name.lower()

    def _is_title_match(doc: dict) -> bool:
        return name_lower in _extract_title(doc["document"]).lower()

    title_matches = [d for d in candidates if _is_title_match(d)]
    other_matches = [d for d in candidates if not _is_title_match(d)]
    return (title_matches + other_matches)[:limit]


# 4. NO-VECTOR baseline - SQL FTS5 keyword search, zero embeddings

def keyword_search(term: str, limit: int = 10, db_path: Path | str = DB_PATH) -> list[dict]:
    """
    Plain keyword/substring search over document text via Chroma's built-in
    FTS5 trigram index. No embeddings, no vector math.
    """
    con = _connect(db_path)
    try:
        cur = con.cursor()
        cur.execute(
            """
            SELECT e.embedding_id, em.string_value AS document
            FROM embedding_fulltext_search fts
            JOIN embedding_metadata em ON em.id = fts.rowid
            JOIN embeddings e ON e.id = fts.rowid
            WHERE fts.embedding_fulltext_search MATCH ?
              AND em.key = ?
            LIMIT ?
            """,
            (term, DOC_KEY, limit),
        )
        return [dict(row) for row in cur.fetchall()]
    finally:
        con.close()


def search_no_vector(query: str, top_k: int = 5, db_path: Path | str = DB_PATH) -> list[dict]:
    """
    NO-VECTOR EXPERIMENT retriever. Same (query, top_k) shape as a vector
    `collection.query()` call, so it can be swapped into a rag_experiment_N.py
    script to compare vectorized vs non-vectorized (pure SQL keyword)
    retrieval. Splits the query into terms and runs an FTS5 OR match.
    """
    terms = [t for t in query.split() if len(t) > 2]
    fts_query = " OR ".join(terms) if terms else query

    con = _connect(db_path)
    try:
        cur = con.cursor()
        cur.execute(
            """
            SELECT e.embedding_id, em.string_value AS document
            FROM embedding_fulltext_search fts
            JOIN embedding_metadata em ON em.id = fts.rowid
            JOIN embeddings e ON e.id = fts.rowid
            WHERE fts.embedding_fulltext_search MATCH ?
              AND em.key = ?
            LIMIT ?
            """,
            (fts_query, DOC_KEY, top_k),
        )
        return [dict(row) for row in cur.fetchall()]
    finally:
        con.close()

STOPWORDS = {
    "a", "an", "and", "the", "of", "in", "on", "at", "for", "to", "is",
    "are", "with", "movie", "movies", "film", "films",
}


def search_multi(query: str, per_term_limit: int = 5, max_results: int = 10, db_path: Path | str = DB_PATH) -> list[dict]:
    """
    Runs keyword_search separately per term in the query (instead of one big
    OR match) and merges the results, ranking documents that matched more
    terms higher. Avoids search_no_vector's problem where a common word like
    "and" matches most of the store and swamps the real matches.
    """
    terms = [t.strip(".,!?").lower() for t in query.split()]
    terms = [t for t in terms if len(t) > 2 and t not in STOPWORDS]
    if not terms:
        terms = [query]

    scores: dict[str, int] = {}
    docs: dict[str, str] = {}
    for term in terms:
        for r in keyword_search(term, limit=per_term_limit, db_path=db_path):
            eid = r["embedding_id"]
            docs[eid] = r["document"]
            scores[eid] = scores.get(eid, 0) + 1

    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:max_results]
    return [{"embedding_id": eid, "document": docs[eid], "matches": n} for eid, n in ranked]

# 5. Corpus utilities - eval-set building, sanity checks
def list_all_ids(db_path: Path | str = DB_PATH) -> list[str]:
    """Return every Chroma embedding_id in the collection."""
    con = _connect(db_path)
    try:
        cur = con.cursor()
        cur.execute("SELECT embedding_id FROM embeddings")
        return [row["embedding_id"] for row in cur.fetchall()]
    finally:
        con.close()


def count_documents(db_path: Path | str = DB_PATH) -> int:
    """Total number of documents/embeddings in the store."""
    con = _connect(db_path)
    try:
        cur = con.cursor()
        cur.execute("SELECT COUNT(*) AS n FROM embeddings")
        return cur.fetchone()["n"]
    finally:
        con.close()


def random_sample(n: int = 5, seed: Optional[int] = None, db_path: Path | str = DB_PATH) -> list[dict]:
    """Random sample of ground-truth documents - for building eval/GT question sets."""
    ids = list_all_ids(db_path)
    if seed is not None:
        random.seed(seed)
    sample_ids = random.sample(ids, min(n, len(ids)))
    docs = get_by_ids(sample_ids, db_path)
    return [{"embedding_id": i, "document": docs.get(i)} for i in sample_ids]


# 6. LLM tool schemas + dispatcher
TOOLS = [
    {
        "name": "search_by_original_id",
        "description": (
            "Ground-truth lookup by the ORIGINAL dataset's own ID (TMDB id from "
            "movies_metadata.csv), not Chroma's internal row index. Use when the "
            "user gives a real dataset ID."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"original_id": {"type": "string"}},
            "required": ["original_id"],
        },
    },
    {
        "name": "search_by_title",
        "description": "Search for a movie by title/name. Ranks title matches above incidental mentions.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["name"],
        },
    },
    {
        "name": "get_by_id",
        "description": "Exact lookup by Chroma's internal embedding_id (not the original dataset ID).",
        "input_schema": {
            "type": "object",
            "properties": {"embedding_id": {"type": "string"}},
            "required": ["embedding_id"],
        },
    },
    {
        "name": "get_by_ids",
        "description": "Batch lookup by Chroma internal embedding_ids.",
        "input_schema": {
            "type": "object",
            "properties": {"embedding_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["embedding_ids"],
        },
    },
    {
        "name": "ids_exist",
        "description": "Check whether a list of Chroma embedding_ids exist.",
        "input_schema": {
            "type": "object",
            "properties": {"embedding_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["embedding_ids"],
        },
    },
    {
        "name": "keyword_search",
        "description": "SQL full-text keyword search over document text. No embeddings involved.",
        "input_schema": {
            "type": "object",
            "properties": {
                "term": {"type": "string"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["term"],
        },
    },
    {
        "name": "search_no_vector",
        "description": (
            "NO-VECTOR baseline retriever for the non-vectorized experiment. "
            "Same (query, top_k) shape as the vector retriever, zero embeddings."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_multi",
        "description": (
            "Runs a separate keyword search per term in the query and merges "
            "the results, ranked by how many terms each document matched."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "per_term_limit": {"type": "integer", "default": 5},
                "max_results": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "list_all_ids",
        "description": "List every Chroma embedding_id in the collection.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "count_documents",
        "description": "Total number of documents in the store.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "random_sample",
        "description": "Random sample of ground-truth documents - for building eval question sets.",
        "input_schema": {
            "type": "object",
            "properties": {"n": {"type": "integer", "default": 5}, "seed": {"type": "integer"}},
        },
    },
]

_TOOL_FUNCTIONS = {
    "search_by_original_id": search_by_original_id,
    "search_by_title": search_by_title,
    "get_by_id": get_by_id,
    "get_by_ids": get_by_ids,
    "ids_exist": ids_exist,
    "keyword_search": keyword_search,
    "search_no_vector": search_no_vector,
    "search_multi": search_multi,
    "list_all_ids": list_all_ids,
    "count_documents": count_documents,
    "random_sample": random_sample,
}


def call_tool(name: str, tool_input: dict):
    """Dispatch an LLM tool call by name to the matching function above."""
    if name not in _TOOL_FUNCTIONS:
        raise KeyError(f"Unknown tool: {name}")
    fn = _TOOL_FUNCTIONS[name]
    return fn(**tool_input)


_HELP = """Commands:
  id        search_by_original_id  - lookup by TMDB id from movies_metadata.csv
  name      search_by_title        - title/name search, re-ranked
  embid     get_by_id              - lookup by Chroma's internal embedding_id
  embids    get_by_ids             - batch lookup, comma-separated embedding_ids
  exists    ids_exist              - check which embedding_ids exist, comma-separated
  keyword   keyword_search         - raw FTS5 keyword search
  novec     search_no_vector       - no-vector baseline retriever (query, top_k)
  multi     search_multi           - per-term fan-out search, merged and ranked
  listids   list_all_ids           - print total count + first 10 embedding_ids
  count     count_documents        - print total document count
  sample    random_sample          - print a random sample of documents
  help      show this list again
  quit      exit
"""

if __name__ == "__main__":
    print(f"Loaded {count_documents()} documents from {DB_PATH}\n")
    print(_HELP)

    while True:
        mode = input("Command: ").strip().lower()

        if mode in ("quit", "exit"):
            break

        elif mode == "help":
            print(_HELP)

        elif mode == "id":
            query = input("  Original (TMDB) ID: ").strip()
            try:
                result = search_by_original_id(query)
            except FileNotFoundError as e:
                print(f"  ! {e}\n")
                continue
            print(f"  -> {result}\n" if result else "  -> No match found.\n")

        elif mode == "name":
            query = input("  Title: ").strip()
            results = search_by_title(query, limit=5)
            if results:
                for r in results:
                    print(f"  [{r['embedding_id']}] {_extract_title(r['document'])}")
                print()
            else:
                print("  -> No match found.\n")

        elif mode == "embid":
            query = input("  Chroma embedding_id: ").strip()
            result = get_by_id(query)
            print(f"  -> {result}\n" if result else "  -> No match found.\n")

        elif mode == "embids":
            raw = input("  Chroma embedding_ids (comma-separated): ").strip()
            ids = [i.strip() for i in raw.split(",") if i.strip()]
            results = get_by_ids(ids)
            if results:
                for eid, doc in results.items():
                    print(f"  [{eid}] {_extract_title(doc)}")
                print()
            else:
                print("  -> No matches found.\n")

        elif mode == "exists":
            raw = input("  Chroma embedding_ids to check (comma-separated): ").strip()
            ids = [i.strip() for i in raw.split(",") if i.strip()]
            print(f"  -> {ids_exist(ids)}\n")

        elif mode == "keyword":
            term = input("  Keyword: ").strip()
            results = keyword_search(term, limit=5)
            if results:
                for r in results:
                    print(f"  [{r['embedding_id']}] {_extract_title(r['document'])}")
                print()
            else:
                print("  -> No match found.\n")

        elif mode == "novec":
            query = input("  Query: ").strip()
            results = search_no_vector(query, top_k=5)
            if results:
                for r in results:
                    print(f"  [{r['embedding_id']}] {_extract_title(r['document'])}")
                print()
            else:
                print("  -> No match found.\n")

        elif mode == "multi":
            query = input("  Query: ").strip()
            results = search_multi(query)
            if results:
                for r in results:
                    print(f"  [{r['embedding_id']}] ({r['matches']} terms) {_extract_title(r['document'])}")
                print()
            else:
                print("  -> No match found.\n")

        elif mode == "listids":
            ids = list_all_ids()
            print(f"  -> {len(ids)} total. First 10: {ids[:10]}\n")

        elif mode == "count":
            print(f"  -> {count_documents()}\n")

        elif mode == "sample":
            n_raw = input("  How many? [5]: ").strip()
            n = int(n_raw) if n_raw else 5
            for r in random_sample(n):
                print(f"  [{r['embedding_id']}] {_extract_title(r['document'])}")
            print()

        else:
            print("  Unknown command - type 'help' to see the list.\n")