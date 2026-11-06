
"""
Wrapper around the original BM25 implementation.

This module exposes a small, easy-to-use interface that can be
imported from other parts of the project without pulling in the full
``bm25`` package.
"""

from pathlib import Path
import pickle
import re
import hashlib
import os
import sys
import tempfile

from .bm25_core import BM25
from data.catalogs import prepare_catalogs
from data.minio_store import sha256
from eval.sources import SOURCES, load_source
from models.query_builder import run_query, parse_filled_query
from models.generation import ask_llm


# Constants used by the orchestrator logic
RRF_K = 60
FINAL_RESULTS = 5

ANSWER_PROMPT = (
    "You recommend movies using ONLY the database results provided. "
    "For every movie you mention, write one short sentence explaining why it fits "
    "the user's request. Base the reason on the description, cast, director, or "
    "genres shown in the results, and do not add facts that are not in them. "
    "Put the citation id in square brackets right after the title, for example "
    "**Title** (year) [PSM1:123] - reason. "
    "Never mention a movie that is not in the results. "
    "If no result fits the request, say so clearly and explain why."
)

CRITIC_PROMPT = (
    "You are a strict fact checker. Compare the ANSWER with the DATABASE RESULTS. "
    "Reply with exactly 'OK' if every claim in the answer is supported by the results. "
    "Otherwise list each unsupported claim on its own line."
)


def year_of(movie):
    return (movie.get("releaseDate") or "")[:4] or "?"


# ---------------------------------------------------------------------------
# Helper methods for the orchestrator workflow.
# ---------------------------------------------------------------------------

def understand(query, template, system_prompt, trace):
    """One LLM call decides: movie request -> filled query, anything else -> direct answer."""

    trace.step("Understand intent")
    raw = ask_llm(
        system_prompt=system_prompt,
        user_input=query,
        quiet=True
    )

    if "<movieQuery>" not in raw and raw.strip():
        trace.add(route="direct", llm_output=raw)
        return None, raw.strip()

    filled = parse_filled_query(raw, template)

    if not filled:
        filled = [(template["keywords"], query)]

    parsed = [
        {
            "field": spec.tag,
            "mode": spec.get("mode"),
            "value": value
        }
        for spec, value in filled
    ]

    print(
        "Searching: "
        + ", ".join(
            f"{p['field']}={p['value']}" for p in parsed
        )
    )

    trace.add(route="search", llm_output=raw, parsed=parsed)

    return filled, None


def fuse(per_source, trace):
    """Merge results from different sources using Reciprocal Rank Fusion."""

    trace.step("Merge sources")

    entries = []

    for hits in per_source.values():
        for rank, (score, movie) in enumerate(hits, start=1):
            entries.append({
                "rrf": 1 / (RRF_K + rank),
                "rank": rank,
                "score": score,
                "movie": movie
            })

    entries.sort(
        key=lambda entry: entry["rrf"],
        reverse=True
    )

    entries = entries[:FINAL_RESULTS]

    trace.add(
        merged=[
            {
                "uid": entry["movie"]["uid"],
                "title": entry["movie"]["title"],
                "rrf": round(entry["rrf"], 5)
            }
            for entry in entries
        ]
    )

    return entries


def format_for_llm(entries):
    lines = []

    for entry in entries:
        movie = entry["movie"]

        lines.append(
            f"- [{movie['uid']}] {movie['title']} ({year_of(movie)})\n"
            f"  Director: {movie.get('director') or 'unknown'}; "
            f"Cast: {', '.join(movie.get('castList', [])[:8]) or 'unknown'}\n"
            f"  {movie.get('description') or 'No description available.'}"
        )

    return "\n".join(lines)


def write_answer(query, context, trace, feedback=""):
    trace.step("Write answer")

    answer = ask_llm(
        system_prompt=ANSWER_PROMPT + feedback,
        user_input=query,
        db_output=context
    )

    trace.add(answer=answer)

    return answer


def verify(answer, entries, trace):
    trace.step("Check citations")

    valid = {
        entry["movie"]["uid"]
        for entry in entries
    }

    cited = set(
        re.findall(r"\[(\w+:\d+)\]", answer)
    )

    invalid = sorted(cited - valid)

    uncited = [
        entry["movie"]["title"]
        for entry in entries
        if (
            entry["movie"]["title"].lower() in answer.lower()
            and entry["movie"]["uid"] not in cited
        )
    ]

    report = {
        "cited": sorted(cited),
        "invalid": invalid,
        "uncited": uncited
    }

    trace.add(**report)

    return report


def critique(answer, context, trace):
    trace.step("Fact-check")

    verdict = ask_llm(
        system_prompt=CRITIC_PROMPT,
        user_input=f"ANSWER:\n{answer}",
        db_output=context,
        quiet=True
    )

    trace.add(verdict=verdict)

    return verdict.strip()


def show_summary(report, verdict, entries, trace):
    by_uid = {
        entry["movie"]["uid"]: entry["movie"]
        for entry in entries
    }

    sources = []

    print("\nSources:")

    for uid in report["cited"]:
        movie = by_uid.get(uid)

        if movie is None:
            print(f"  [{uid}] NOT in the retrieved results")
            continue

        print(f"  [{uid}] {movie['title']} <- {movie['file']}")

        sources.append({
            "uid": uid,
            "title": movie["title"],
            "file": movie["file"]
        })

    if not report["cited"]:
        print("  none cited")

    citation_check = "citations OK"

    if report["invalid"] or report["uncited"]:
        citation_check = (
            f"citation problems "
            f"(unknown ids: {report['invalid'] or 'none'}, "
            f"uncited: {report['uncited'] or 'none'})"
        )

    fact_check = (
        "fact-check OK"
        if verdict.upper().startswith("OK")
        else f"fact-check: {verdict}"
    )

    print(f"Checks: {citation_check} | {fact_check}")

    trace.add(sources=sources)


# ---------------------------------------------------------------------------
# BM25 Search implementation.
# ---------------------------------------------------------------------------

class BM25Search:
    """Pre-indexed BM25 search over the PSM sources."""

    def _load_or_build_index(self, name):
        """Load an existing BM25 index or build a new one."""

        root = Path(__file__).resolve().parent.parent
        source_path = self.catalog_dir / SOURCES[name]["file"].name
        # A changed XML file, mapping, implementation, or interpreter needs a new index.
        dependencies = (
            source_path, root / "retrieval" / "search_fields.yaml",
            root / "retrieval" / "metadata_mapping.yaml",
            root / "retrieval" / "bm25_core.py", root / "eval" / "sources.py",
        )
        fingerprint = hashlib.sha256(
            (str(sys.version_info[:2]) + "|".join(
                sha256(path) if path.exists() else "missing" for path in dependencies
            )).encode()
        ).hexdigest()[:20]
        index_dir = Path(os.getenv("INDEX_DIR", str(root / "data" / "indexes")))
        index_path = index_dir / f"{name}-{fingerprint}.pkl"

        if index_path.exists():
            with open(index_path, "rb") as f:
                return pickle.load(f)

        # Build a new index.
        movies = load_source(name, source_path)
        # Indexing progress can be monitored here if desired
        index = BM25(movies)

        index_dir.mkdir(parents=True, exist_ok=True)

        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(dir=index_dir, delete=False) as handle:
                temporary_path = Path(handle.name)
                pickle.dump(index, handle)
            temporary_path.replace(index_path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

        return index

    def __init__(self, sources=None):
        if sources is None:
            sources = SOURCES

        self.catalog_dir = prepare_catalogs()

        # Build an index for each source.
        self.indexes = {
            name: self._load_or_build_index(name)
            for name in sources
        }

    def search(self, filled, limit_per_source=5):
        """Run a BM25 query against every source."""

        return {
            name: run_query(
                index,
                filled,
                limit=limit_per_source
            )
            for name, index in self.indexes.items()
        }


__all__ = ["BM25Search"]
