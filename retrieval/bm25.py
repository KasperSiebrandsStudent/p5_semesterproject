"""
Wrapper around the original BM25 implementation.

This module exposes a small, easy‑to‑use interface that can be
imported from other parts of the project without pulling in the full
``bm25`` package.
"""

from pathlib import Path
import pickle
import json
import re
from bm25.bm25 import BM25
from bm25.sources import SOURCES, load_source
from bm25.query_builder import run_query, parse_filled_query, build_system_prompt, load_template
from models.generation import ask_llm
from bm25.tracing import Trace

# Constants used by the orchestrator logic
RRF_K = 60
FINAL_RESULTS = 5

ANSWER_PROMPT = (
    "You recommend movies using ONLY the database results provided. "
    "After every movie you mention, cite its id exactly as written in square brackets, "
    "for example [PSM1:123]. Never mention a movie that is not in the results. "
    "If no result fits the request, say so clearly."
)

CRITIC_PROMPT = (
    "You are a strict fact checker. Compare the ANSWER with the DATABASE RESULTS. "
    "Reply with exactly 'OK' if every claim in the answer is supported by the results. "
    "Otherwise list each unsupported claim on its own line."
)


def year_of(movie):
    return (movie.get("releaseDate") or "")[:4] or "?"

# ---------------------------------------------------------------------------
# Helper methods for the orchestrator workflow (moved from bm25/orchestrator).
# ---------------------------------------------------------------------------

def understand(query, template, system_prompt, trace):
    """One LLM call decides: movie request -> filled query, anything else -> direct answer."""
    trace.step("Understand intent")
    raw = ask_llm(system_prompt=system_prompt, user_input=query, quiet=True)

    if "<movieQuery>" not in raw and raw.strip():
        trace.add(route="direct", llm_output=raw)
        return None, raw.strip()

    filled = parse_filled_query(raw, template)
    if not filled:
        filled = [(template["keywords"], query)]

    parsed = [
        {"field": spec.tag, "mode": spec.get("mode"), "value": value}
        for spec, value in filled
    ]
    print("Searching: " + ", ".join(f"{p['field']}={p['value']}" for p in parsed))
    trace.add(route="search", llm_output=raw, parsed=parsed)
    return filled, None


def fuse(per_source, trace):
    """BM25 scores from different sources are not comparable, so merge by rank (RRF)."""
    trace.step("Merge sources")
    entries = []
    for hits in per_source.values():
        for rank, (score, movie) in enumerate(hits, start=1):
            entries.append({"rrf": 1 / (RRF_K + rank), "rank": rank, "score": score, "movie": movie})

    entries.sort(key=lambda entry: entry["rrf"], reverse=True)
    entries = entries[:FINAL_RESULTS]

    trace.add(
        merged=[
            {"uid": e["movie"]["uid"], "title": e["movie"]["title"], "rrf": round(e["rrf"], 5)}
            for e in entries
        ]
    )
    return entries


def format_for_llm(entries):
    lines = []
    for entry in entries:
        movie = entry["movie"]
        lines.append(
            f"- [{movie['uid']}] {movie['title']} ({year_of(movie)})\n"
            f"  Director: {movie['director'] or 'unknown'}; "
            f"Cast: {', '.join(movie['castList'][:8]) or 'unknown'}\n"
            f"  {movie['description'] or 'No description available.'}"
        )
    return "\n".join(lines)


def write_answer(query, context, trace, feedback=""):
    trace.step("Write answer")
    answer = ask_llm(
        system_prompt=ANSWER_PROMPT + feedback,
        user_input=query,
        db_output=context,
    )
    trace.add(answer=answer)
    return answer


def verify(answer, entries, trace):
    trace.step("Check citations")
    valid = {entry["movie"]["uid"] for entry in entries}
    cited = set(re.findall(r"\[(\w+:\d+)\]", answer))
    invalid = sorted(cited - valid)
    uncited = [
        entry["movie"]["title"]
        for entry in entries
        if entry["movie"]["title"].lower() in answer.lower() and entry["movie"]["uid"] not in cited
    ]
    report = {"cited": sorted(cited), "invalid": invalid, "uncited": uncited}
    trace.add(**report)
    return report


def critique(answer, context, trace):
    trace.step("Fact-check")
    verdict = ask_llm(
        system_prompt=CRITIC_PROMPT,
        user_input=f"ANSWER:\n{answer}",
        db_output=context,
        quiet=True,
    )
    trace.add(verdict=verdict)
    return verdict.strip()


def show_summary(report, verdict, entries, trace):
    by_uid = {entry["movie"]["uid"]: entry["movie"] for entry in entries}
    sources = []

    print("\nSources:")
    for uid in report["cited"]:
        movie = by_uid.get(uid)
        if movie is None:
            print(f"  [{uid}] NOT in the retrieved results")
            continue
        print(f"  [{uid}] {movie['title']} <- {movie['file']}")
        sources.append({"uid": uid, "title": movie["title"], "file": movie["file"]})
    if not report["cited"]:
        print("  none cited")

    citation_check = "citations OK"
    if report["invalid"] or report["uncited"]:
        citation_check = f"citation problems (unknown ids: {report['invalid'] or 'none'}, uncited: {report['uncited'] or 'none'})"
    fact_check = "fact-check OK" if verdict.upper().startswith("OK") else f"fact-check: {verdict}"
    print(f"Checks: {citation_check} | {fact_check}")

    trace.add(sources=sources)

# ---------------------------------------------------------------------------
# End of helper functions.
# ---------------------------------------------------------------------------

class BM25Search:
    """Pre‑indexed BM25 search over the two PSM sources.

    Parameters
    ----------
    sources:
        Optional mapping of source names to ``load_source`` configs.  By
        default the two PSM sources defined in ``bm25.sources`` are
        loaded.
    """

    def _load_or_build_index(self, name):
        """Return a BM25 index for *name*, loading from disk if possible.

        The index is stored as a pickle in ``data/indexes/<name>.pkl``.
        If the file is missing, the source data is loaded, the BM25 index is built
        and written to disk for future runs.
        """
        index_dir = Path("data", "indexes")
        index_path = index_dir / f"{name}.pkl"
        if index_path.exists():
            with open(index_path, "rb") as f:
                return pickle.load(f)
        # Build new index
        movies = load_source(name)
        index = BM25(movies)
        index_dir.mkdir(parents=True, exist_ok=True)
        with open(index_path, "wb") as f:
            pickle.dump(index, f)
        return index

    def __init__(self, sources=None):
        if sources is None:
            sources = SOURCES
        # Build a BM25 index for each source, reusing existing pickles.
        self.indexes = {name: self._load_or_build_index(name) for name in sources}
        # Create a simple JSON file describing the index for easy reading.
        info_path = Path("retrieval", "index_info.json")
        if not info_path.exists():
            with open(info_path, "w") as f:
                json.dump({"title": "bm25", "description": "bm25"}, f)

    def search(self, filled, limit_per_source=5):
        """Run a BM25 query against every source.

        Parameters
        ----------
        filled:
            The list of ``(spec, value)`` pairs produced by the query
            builder.  See :func:`bm25.query_builder.run_query`.
        limit_per_source:
            How many hits to return per source.

        Returns
        -------
        dict
            Mapping from source name to a list of ``(score, movie)`` tuples.
        """
        return {
            name: run_query(index, filled, limit=limit_per_source)
            for name, index in self.indexes.items()
        }

__all__ = ["BM25Search"]
