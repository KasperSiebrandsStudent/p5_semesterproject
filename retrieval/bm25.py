
"""
Wrapper around the original BM25 implementation.

This module exposes a small, easy-to-use interface that can be
imported from other parts of the project without pulling in the full
``bm25`` package.
"""

from pathlib import Path
import pickle
import re
import json
import hashlib

from .bm25_core import BM25, has_method
from .dense import BGERetriever, DEFAULT_MODEL
from .fusion import DEFAULT_MODE, mode_weights, reciprocal_rank_fusion, title_matches_query
from eval.sources import SOURCES, load_metadata_mapping, load_source
from models.query_builder import matches, run_query, parse_filled_query
from models.generation import ask_llm
from eval.semantics import score_answer
from eval.citations import citations, binding_report
from config import load_yaml, project_path


# Constants used by the orchestrator logic
FUSION_CONFIG = load_yaml("fusion.yaml")
INDEX_METHOD_CONFIG = load_yaml("index_method_settings.yaml")
RRF_K = FUSION_CONFIG["rrf_k"]
FINAL_RESULTS = FUSION_CONFIG["final_results"]

ANSWER_PROMPT = (
    "Answer the user's question using ONLY the database records provided. "
    "Answer naturally in at most three short sentences or three bullet points; "
    "do not show reasoning or discuss the search process. "
    "Synthesize the supplied facts into fluent prose; do not copy the metadata "
    "fields as a checklist or repeat the same fact in several formats. "
    "For recommendations, explain briefly why each programme fits using only its "
    "title, description, cast, director, genres, or other supplied metadata. "
    "For detail questions, answer directly from the matching record, including "
    "duration, broadcaster, languages, age rating, availability, or programme URL "
    "when those fields are supplied. Never invent missing fields, live status, "
    "broadcast schedules, or facts from memory. "
    "Cite every programme with its supplied uid in square brackets, for example "
    "**Title** [ARD:123] - details. "
    "If the records do not answer the question, say that clearly."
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


def fuse(per_source, trace, query=None):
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

    entries.sort(key=lambda entry: (
        -int(title_matches_query(entry["movie"], query)),
        -entry["rrf"],
        str(entry["movie"].get("uid") or entry["movie"].get("id") or ""),
    ))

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


def format_for_llm(entries, search_query=None, filters=None):
    lines = []

    if search_query or filters:
        lines.append("Search interpretation:")
        if search_query:
            lines.append(f"- Text query: {search_query}")
        for field, value in (filters or {}).items():
            lines.append(f"- Filter {field}: {value}")
        lines.append("")

    for entry in entries:
        movie = entry["movie"]

        lines.append(
            f"- [{movie['uid']}] {movie['title']} ({year_of(movie)})\n"
            f"  Source: {movie.get('source') or movie.get('source_psm') or 'unknown'}\n"
            f"  Director: {movie.get('director') or 'unknown'}; "
            f"Cast: {', '.join(movie.get('castList', [])[:8]) or 'unknown'}\n"
            f"  Genres: {movie.get('genres') or 'unknown'}; "
            f"Duration: {movie.get('duration') or movie.get('duration_s') or 'unknown'}\n"
            f"  Audio languages: {movie.get('audio_languages') or 'unknown'}; "
            f"Subtitles: {movie.get('subtitle_languages') or 'unknown'}\n"
            f"  Age rating: {movie.get('age_rating') or 'unknown'}; "
            f"Available until: {movie.get('available_until') or 'unknown'}\n"
            f"  Programme URL: {movie.get('programme_url') or 'not provided'}\n"
            f"  {movie.get('description') or 'No description available.'}"
        )
        if movie.get("live"):
            schedule = f"  Broadcast on {movie.get('channel') or 'unknown channel'}"
            if movie.get("start_time"):
                schedule += f", starts {movie['start_time']}"
            if movie.get("end_time"):
                schedule += f", ends {movie['end_time']}"
            lines.append(schedule + " (UTC, from the programme guide)")
        if movie.get("metadata_missing"):
            lines.append(
                "  Unavailable metadata: "
                + ", ".join(movie["metadata_missing"])
            )

    return "\n".join(lines)


def write_answer(query, context, trace, feedback=""):
    trace.step("Write answer")
    full_trace = json.dumps(
        trace.record,
        indent=2,
        default=str,
        ensure_ascii=False,
    )
    context_with_trace = (
        f"{context}\n\nFull execution trace:\n{full_trace}"
        if context
        else f"Full execution trace:\n{full_trace}"
    )

    answer = ask_llm(
        system_prompt=ANSWER_PROMPT + feedback,
        user_input=query,
        db_output=context_with_trace,
        trace=trace,
    )

    trace.add(answer=answer)

    return answer


def verify(answer, entries, trace):
    trace.step("Check citations")

    valid = {
        entry["movie"]["uid"]
        for entry in entries
    }

    cited = set(citations(answer))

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
        "uncited": uncited,
        "citation_status": "missing" if not cited else ("invalid" if invalid or uncited else "valid"),
        "fact_status": "not_checked",
        "citation_binding": binding_report(answer),
    }

    trace.add(**report)

    return report


def semantic_faithfulness(answer, entries, trace):
    trace.step("Semantic faithfulness")
    scores = score_answer(answer, entries)
    evidence = [entry["movie"] for entry in entries]
    evidence_hash = hashlib.sha256(json.dumps(evidence, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()
    trace.add(semantic_faithfulness=scores, fact_status="not_checked",
              evidence_sha256=evidence_hash,
              semantic_metric="cosine_similarity_not_factual_verdict",
              evidence=evidence)
    return scores


def show_summary(report, semantic_scores, entries, trace):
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

    citation_check = "citations OK" if report["cited"] else "no citations to verify"

    if report["invalid"] or report["uncited"]:
        citation_check = (
            f"citation problems "
            f"(unknown ids: {report['invalid'] or 'none'}, "
            f"uncited: {report['uncited'] or 'none'})"
        )

    print(f"Checks: {citation_check}")
    if semantic_scores:
        for item in semantic_scores:
            print(f"  semantic similarity [{item['uid']}]: {item['score']:.6f}")
    else:
        print("  semantic similarity: no valid cited records")

    trace.add(sources=sources)


# ---------------------------------------------------------------------------
# BM25 Search implementation.
# ---------------------------------------------------------------------------

class BM25Search:
    """Hybrid BM25 and BGE-M3 search over the PSM sources."""

    def _load_or_build_index(self, name):
        """Load an existing BM25 index or build a new one."""

        index_dir = project_path(load_yaml("index_method_settings.yaml")["index_dir"])
        index_path = index_dir / f"{name}.pkl"

        if index_path.exists():
            with open(index_path, "rb") as f:
                index = pickle.load(f)
            configured = load_metadata_mapping()
            expected = {
                field: float(config.get("weight", 1.0))
                for field, config in configured.items()
                if has_method(config, "bm25")
            }
            actual = {
                field: details["weight"]
                for field, details in index.fields.items()
            }
            if actual == expected:
                return index

        # Build a new index.
        movies = load_source(name)
        # Indexing progress can be monitored here if desired
        index = BM25(
            movies,
            field_config=load_metadata_mapping(),
            k1=INDEX_METHOD_CONFIG["k1"],
            b=INDEX_METHOD_CONFIG["b"],
        )

        index_dir.mkdir(parents=True, exist_ok=True)

        with open(index_path, "wb") as f:
            pickle.dump(index, f)

        return index

    def __init__(self, sources=None, dense=True, dense_model=None):
        if sources is None:
            sources = SOURCES
        self.dense = dense
        self.dense_model = dense_model

        # Build an index for each source.
        self.indexes = {
            name: self._load_or_build_index_with_logging(name)
            for name in sources
        }
        self.dense_indexes = {}
        if self.dense:
            self.dense_indexes = {
                name: BGERetriever(
                    index.movies,
                    model_name=self.dense_model or DEFAULT_MODEL,
                    cache_path=project_path(
                        load_yaml("dense.yaml")["cache_dir"]
                    ) / f"{name}.npz",
                ).prepare()
                for name, index in self.indexes.items()
            }

        # Create a metadata mapping file if it doesn't exist.
    def _load_or_build_index_with_logging(self, name):
        print(f"Loading BM25 index '{name}'...", flush=True)
        index = self._load_or_build_index(name)
        print(f"BM25 index '{name}' ready.", flush=True)
        return index

    def search(self, filled, limit_per_source=5, source_constraints=None, mode=None):
        """Return the production hybrid RRF ranking for each source."""
        return {
            source: branches["rrf"]
            for source, branches in self.search_rankings(
                filled,
                limit_per_source=limit_per_source,
                source_constraints=source_constraints,
                mode=mode,
            ).items()
        }

    def search_rankings(self, filled, limit_per_source=10, source_constraints=None, mode=None):
        """Return independent BM25, dense, and hybrid RRF rankings for evaluation."""
        weights = mode_weights(mode or DEFAULT_MODE)

        embedded_sources = [
            value for spec, value in filled
            if spec.get("mode") == "source"
        ]
        requested_sources = embedded_sources[:]
        if source_constraints is not None:
            requested_sources.extend(
                [source_constraints]
                if isinstance(source_constraints, str)
                else source_constraints
            )
        requested_sources = {str(source).casefold() for source in requested_sources}
        source_scoped = bool(requested_sources)
        searchable = [(spec, value) for spec, value in filled if spec.get("mode") != "source"]

        if any(spec.get("mode") == "live" for spec, _ in searchable):
            live = self._search_live(searchable, limit_per_source, requested_sources)
            return {
                source: {"bm25": hits, "dense": [], "rrf": hits}
                for source, hits in live.items()
            }

        results = {
            name: {"bm25": [], "dense": [], "rrf": []}
            for name in self.indexes
        }
        for name, index in self.indexes.items():
            if source_scoped and name.casefold() not in requested_sources:
                continue

            lexical = run_query(index, searchable, limit=len(index.movies))
            if not self.dense:
                results[name] = {
                    "bm25": lexical[:limit_per_source],
                    "dense": [],
                    "rrf": lexical[:limit_per_source],
                }
                continue

            search_text = " ".join(
                value for spec, value in searchable
                if spec.get("mode") == "search"
            )
            filters = [
                (spec, value)
                for spec, value in searchable
                if spec.get("mode") not in ("search", "source")
            ]
            dense_index = self.dense_indexes[name]
            dense_hits = [
                (score, movie)
                for score, movie in dense_index.search(
                    search_text,
                    limit=len(index.movies),
                )
                if all(matches(movie, spec, value) for spec, value in filters)
            ]
            hybrid = reciprocal_rank_fusion(
                lexical,
                dense_hits,
                k=RRF_K,
                limit=limit_per_source,
                weights=[weights["bm25"], weights["dense"]],
                query=search_text,
            )
            results[name] = {
                "bm25": lexical[:limit_per_source],
                "dense": dense_hits[:limit_per_source],
                "rrf": hybrid,
            }
        return results

    def _search_live(self, searchable, limit_per_source, requested_sources, now=None):
        """Search the programme guide instead of the catalogue (FunctionGemma's live field).

        The guide comes from data/psm/live.py, cached and fetched again when it
        is old. Only programmes on air in the asked window are kept ("next" keeps
        the first one per channel), the channel field is looked up in the
        configured channel aliases, and any search text ranks them with BM25.
        Without search text they keep the order of the guide: by channel (in
        config order) for one moment, by start time for a window.
        """
        from data.psm.live import GUIDE, channels, resolve_channels
        from models.query_builder import live_window

        when = next(value for spec, value in searchable if spec.get("mode") == "live")
        channel_values = [value for spec, value in searchable if spec.get("field") == "channel"]
        wanted = resolve_channels(channel_values) if channel_values else None
        search_text = " ".join(value for spec, value in searchable if spec.get("mode") == "search")
        filters = [
            (spec, value) for spec, value in searchable
            if spec.get("mode") not in ("search", "live")
            # a known channel is matched by its aliases, an unknown one by its text
            and not (spec.get("field") == "channel" and wanted)
        ]
        window_start, window_end = live_window(when, now)
        moment = window_end is not None and window_start == window_end

        results = {name: [] for name in self.indexes}
        for name in self.indexes:
            if requested_sources and name.casefold() not in requested_sources:
                continue
            psm = SOURCES[name].get("psm")
            if not psm:
                continue
            order = {channel: i for i, channel in enumerate(channels(psm))}
            hits = [
                dict(record, uid=f"{name}:live-{number}")
                for number, record in enumerate(GUIDE.records(psm), start=1)
                if (not wanted or (psm, record["channel"]) in wanted)
                and matches(record, {"mode": "live"}, when)
                and all(matches(record, spec, value) for spec, value in filters)
            ]
            if window_end is None:  # next: the first programme to start on each channel
                first = {}
                for record in sorted(hits, key=lambda r: r["start_time"]):
                    first.setdefault(record["channel"], record)
                hits = list(first.values())

            key = (
                (lambda r: (order.get(r["channel"], len(order)), r["start_time"]))
                if moment or window_end is None
                else (lambda r: (r["start_time"], order.get(r["channel"], len(order))))
            )
            ranked = [(0.0, record) for record in sorted(hits, key=key)]
            if search_text:
                # the text ranks what is on air; it does not remove the rest, so
                # "something on ARD at 20:00" still lists ARD at 20:00
                matched = BM25(hits, field_config=load_metadata_mapping()).search(search_text, limit=len(hits))
                first = {id(record) for _, record in matched}
                ranked = matched + [pair for pair in ranked if id(pair[1]) not in first]
            results[name] = ranked[:limit_per_source]
        return results


__all__ = ["BM25Search"]
