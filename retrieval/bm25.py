
"""
Wrapper around the original BM25 implementation.

This module exposes a small, easy-to-use interface that can be
imported from other parts of the project without pulling in the full
``bm25`` package.
"""

from pathlib import Path
import pickle
import re
import unicodedata

from data.psm.normalize import seconds
from data.psm.mapping import is_promotional_clip

from .bm25_core import BM25, has_method
from .dense import BGERetriever, DEFAULT_MODEL
from .fusion import DEFAULT_MODE, mode_weights, reciprocal_rank_fusion, title_matches_query
from eval.sources import SOURCES, load_metadata_mapping, load_source
from eval.tracing import operation
from models.query_builder import LOCAL, matches, on_air, parse_filled_query, run_query, to_time
from models.generation import ask_llm
from eval.semantics import score_answer
from config import load_yaml, project_path
from models.response_language import response_prompt
from models.catalogue_presentation import release_year, title_presentation
from data import clock


# Constants used by the orchestrator logic
FUSION_CONFIG = load_yaml("fusion.yaml")
INDEX_METHOD_CONFIG = load_yaml("index_method_settings.yaml")
RRF_K = FUSION_CONFIG["rrf_k"]
FINAL_RESULTS = FUSION_CONFIG["final_results"]

ANSWER_PROMPT = (
    "Answer the user's question using ONLY the database records provided. "
    "Structure every answer in two parts, in this order. "
    "Part 1, the answer: open with one to three friendly sentences that answer the "
    "question directly, naming the programme or programmes that fit best. "
    "Part 2, all results: after a blank line, write the heading **All results** and "
    "then a numbered list with EVERY database record provided, one record per item, "
    "in the order they are given; never skip, merge or reorder records, also when "
    "they fit the question poorly. Each item is the bold title, its uid in square "
    "brackets. Clearly identify results marked as weaker matches, and do not claim they satisfy the request. "
    "For each result include "
    "one short sentence on what it is, plus any available channel "
    "and local start/end time for a guide airing. Omit unavailable fields rather "
    "than writing N/A, unknown, or a list of missing metadata. If the user explicitly "
    "asks for a missing fact, say that it is not available. "
    "For live TV, treat each channel airing as a separate item, even when the "
    "programme title is identical on two channels; cite each airing's own uid. "
    "Put a blank line before and after the list. "
    "Close with a brief offer to help with anything else. "
    "Do not show reasoning or discuss the search process. "
    "Synthesize the supplied facts into fluent prose; do not copy the metadata "
    "fields as a checklist or repeat the same fact in several formats. "
    "For recommendations, explain briefly why each programme fits using only its "
    "title, description, cast, director, genres, or other supplied metadata. "
    "For detail questions, answer directly from the matching record, including "
    "duration, broadcaster, languages, age rating, availability, or programme URL "
    "when those fields are supplied. Express runtimes in minutes. "
    "Never invent missing fields, live status, "
    "broadcast schedules, or facts from memory. "
    "When availability is unknown, say playback is unverified and do not say it is available to watch. "
    "A catalogue listing or a matching publication region is not proof of playback. "
    "For viewing questions, distinguish a guide airing from an on-demand listing. "
    "When asked where to watch a named programme, answer for that programme. "
    "If a programme URL or live channel page is supplied, direct the user to the link on that programme's card. "
    "If it has no applicable link, say that a watch link is unavailable in the results. "
    "Report the channel and local times from the guide. Confirm replay availability only from catalogue evidence. "
    "For a live match request, only cite a programme as a match when its metadata identifies a match broadcast. "
    "If the guide results do not confirm a match, say that in part 1 without claiming "
    "the full schedule has none; still list every record under All results, but never "
    "describe an unrelated programme as the match. "
    "Cite every programme with its supplied uid in square brackets, for example "
    "**Title** [ARD:123] - details. "
    "If the records do not answer the question, say that clearly. "
    "Use the supplied display titles; a missing-title label is not a programme name. "
    "Do not append guessed years or unknown-year markers to titles."
)

def year_of(movie):
    return (movie.get("releaseDate") or "")[:4] or "?"


def search_results(event, hits):
    if "kind" not in event:
        return
    fields = ("uid", "title", "description", "channel", "start_time", "end_time", "duration",
              "releaseDate", "genres", "director", "castList", "audio_languages",
              "subtitle_languages", "subtitles_available", "age_rating", "available_from", "available_until", "metadata_missing")
    event["returned"] = len(hits)
    event["results"] = [
        {"rank": rank, "score": score, **{key: movie[key] for key in fields if key in movie}}
        for rank, (score, movie) in enumerate(hits, start=1)
    ]


def search_parameters(filters):
    return [
        {"field": spec.get("field") or spec.get("mode"), "operation": spec.get("mode"), "value": value}
        for spec, value in filters
    ]


def include_promotional_clips(query):
    """Include trailers and similar clips only when explicitly requested."""
    return bool(re.search(r"\b(?:trailers?|teasers?|promos?|promotions?)\b", str(query or ""), re.I))


def programme_title_variants(title):
    """Match punctuation and accent variants, with or without a series prefix."""
    variants = [title]
    if "/" in title:
        variants.extend(re.split(r"\s+[-–—]\s+", title, maxsplit=1)[1:])
    return {
        " ".join(re.findall(r"\w+", "".join(
            char for char in unicodedata.normalize("NFKD", value.casefold())
            if not unicodedata.combining(char)
        )))
        for value in variants
    }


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


def fuse(per_source, trace, query=None, relevance=None):
    """Merge the broadcasters' lists into the programmes passed to the answer.

    Merge by position within each broadcaster, with exact titles first.
    Cosine similarity is recorded for inspection and does not affect the merge.
    """

    trace.step("Merge sources")
    relevance = relevance or {}
    entries = []
    for hits in per_source.values():
        for rank, (score, movie) in enumerate(hits, start=1):
            entries.append({"rrf": 1 / (RRF_K + rank), "rank": rank, "score": score, "movie": movie,
                            "cosine": (relevance.get(movie["uid"]) or {}).get("cosine"),
                            "keyword": (relevance.get(movie["uid"]) or {}).get("keyword")})

    entries.sort(key=lambda entry: (
        -int(title_matches_query(entry["movie"], query)),
        -entry["rrf"],
        str(entry["movie"].get("uid") or entry["movie"].get("id") or ""),
    ))
    entries = entries[:FINAL_RESULTS]

    trace.add(
        merged=[
            {"uid": entry["movie"]["uid"], "title": entry["movie"]["title"], "rrf": round(entry["rrf"], 5),
             "source": entry["movie"].get("source"), "rank_in_source": entry["rank"],
             "cosine": None if entry["cosine"] is None else round(entry["cosine"], 4)}
            for entry in entries
        ],
        below_relevance=[],
    )
    return entries


# Metadata the answer model does not get, for the context ablation of the benchmark
# (eval/benchmark/setups.py): the programme fields of these groups read "unknown".
CONTEXT_GROUPS = {
    "description": ("description",),
    "people": ("director", "castList"),
    "genres": ("genres",),
    "languages": ("audio_languages", "subtitle_languages", "subtitles_available"),
    "availability": ("available_from", "available_until", "availability_status", "publication_region"),
    "duration": ("duration", "duration_s"),
    "age_rating": ("age_rating",),
}
HIDDEN_CONTEXT_FIELDS = ()  # empty in the chat


def without_fields(movie, fields):
    """The programme with those fields removed, as if the catalogue did not have them."""
    return {key: value for key, value in movie.items() if key not in fields} if fields else movie


def format_for_llm(entries, search_query=None, filters=None, response_language=None):
    from data.psm.live import live_watch_url

    lines = []

    if search_query or filters:
        lines.append("Search interpretation:")
        if search_query:
            lines.append(f"- Text query: {search_query}")
        for field, value in (filters or {}).items():
            lines.append(f"- Filter {field}: {value}")
        lines.append("")

    for entry in entries:
        movie = without_fields(entry["movie"], HIDDEN_CONTEXT_FIELDS)
        duration_seconds = seconds(movie.get("duration") or movie.get("duration_s"))
        duration = (
            f"{(duration_seconds + 30) // 60} minutes"
            if duration_seconds else "unknown"
        )

        shown_title = title_presentation(movie, response_language)['title']
        year = release_year(movie)
        heading = shown_title + (f" ({year})" if year else "")
        lines.append(
            f"- [{movie['uid']}] {heading}\n"
            f"  Source: {movie.get('source') or movie.get('source_psm') or 'unknown'}\n"
            f"  Director: {movie.get('director') or 'unknown'}; "
            f"Cast: {', '.join(movie.get('castList', [])[:8]) or 'unknown'}\n"
            f"  Genres: {movie.get('genres') or 'unknown'}; "
            f"Duration: {duration}\n"
            f"  Audio languages: {movie.get('audio_languages') or 'unknown'}; "
            f"Subtitles: {movie.get('subtitle_languages') or ('available, language unknown' if movie.get('subtitles_available') else 'unknown')}\n"
            f"  Age rating: {movie.get('age_rating') or 'unknown'}; "
            f"Available from: {movie.get('available_from') or 'unknown'}; "
            f"Available until: {movie.get('available_until') or 'unknown'}\n"
            f"  Publication region: {movie.get('publication_region') or 'unknown'} "
            f"(ARD region is inferred from its geo-block flag)\n"
            f"  Availability: {movie.get('availability_status') or 'unknown'}\n"
            f"  Relevance: {'weaker match' if movie.get('weaker_match') else 'ranked match'}\n"
            f"  Programme URL: {movie.get('programme_url') or 'not provided'}\n"
            f"  {movie.get('description') or 'No description available.'}"
        )
        for field, label in (("season_number", "Season"), ("episode_number", "Episode")):
            if movie.get(field) is not None:
                lines.append(f"  {label}: {movie[field]}")
        if movie.get("live"):
            schedule = f"  Broadcast on {movie.get('channel') or 'unknown channel'}"
            for field, label in (("start_time", "starts"), ("end_time", "ends")):
                moment = to_time(movie.get(field))
                if moment is not None:
                    local = moment.astimezone(LOCAL).isoformat(timespec="minutes")
                    schedule += f", {label} {local}"
            lines.append(schedule + f" ({LOCAL}, from the programme guide)")
            end = to_time(movie.get("end_time"))
            start = to_time(movie.get("start_time"))
            now = clock.now()
            status = ("ended" if end and end <= now else
                      "scheduled" if start and start > now else
                      "on air" if on_air(movie, now=now) else "time unconfirmed")
            lines.append(f"  Guide status: {status}")
            url = live_watch_url(movie, now)
            if url:
                lines.append(f"  Live channel page: {url}")
        else:
            lines.append("  Listing type: on-demand catalogue")
    return "\n".join(lines)


def write_answer(query, context, trace, feedback="", history=(), history_summary="", response_language=None):
    trace.step("Write answer")

    answer = ask_llm(
        system_prompt=response_prompt(ANSWER_PROMPT + feedback, response_language),
        user_input=query,
        db_output=context,
        trace=trace,
        history=history,
        history_summary=history_summary,
        **({"response_language": response_language} if response_language else {}),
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
        re.findall(r"\[([^\]\s]+)\]", answer)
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


def semantic_faithfulness(answer, entries, trace, query=None):
    trace.step("Semantic faithfulness")
    query_answer = {}
    with operation("tool", "Cited answer similarity"):
        if query:
            scores = score_answer(answer, entries, query=query, query_answer=query_answer)
        else:
            scores = score_answer(answer, entries)
    trace.add(semantic_faithfulness=scores, query_answer_similarity=query_answer.get("score"),
              semantic_model=DEFAULT_MODEL if scores else None)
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

        origin = movie.get("file") or ("programme guide" if movie.get("live") else "catalogue")
        print(f"  [{uid}] {movie['title']} <- {origin}")

        sources.append({
            "uid": uid,
            "title": movie["title"],
            "file": origin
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

    # Which searches rank the programmes. The chat uses both; eval/benchmark
    # switches one off for the ablation: ("bm25",) is keyword search only and
    # ("dense",) is meaning search only. Filters apply in every case.
    retrievers = ("bm25", "dense")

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
            # an index from before live TV left the catalogue still holds old
            # guide slots, which the chat would show as on air; build it again
            stale_live = any(movie.get("live") for movie in index.movies)
            if actual == expected and not stale_live:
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

    def search_rankings(self, filled, limit_per_source=10, source_constraints=None, mode=None,
                        *, programme_title=None, include_live=False):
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
        search_text = " ".join(value for spec, value in searchable if spec.get("mode") == "search")
        filters = [(spec, value) for spec, value in searchable if spec.get("mode") != "search"]
        parameters = search_parameters(filters)
        show_promos = include_promotional_clips(" ".join([search_text, str(programme_title or "")]))

        if programme_title:
            return self._programme_rankings(programme_title, limit_per_source, requested_sources, show_promos=show_promos,
                                            filters=[item for item in filters if item[0].get("mode") == "availability"])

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
        # meaning search only (the benchmark's ablation): no keyword search and no fusion; the
        # dense search applies the filters itself. Without search words there is nothing to rank
        # by meaning, so the catalogue filters still list the programmes.
        dense_only = bool(self.dense and search_text and "bm25" not in self.retrievers)
        for name, index in self.indexes.items():
            if source_scoped and name.casefold() not in requested_sources:
                continue

            if dense_only:
                lexical = []
            else:
                with operation("search", "BM25" if search_text else "Catalogue filters",
                               provider=name, query=search_text, filters=parameters,
                               limit=limit_per_source) as event:
                    lexical = run_query(index, searchable, limit=len(index.movies), counts=event)
                    if not show_promos:
                        lexical = [(score, movie) for score, movie in lexical if not is_promotional_clip(movie)]
                    search_results(event, lexical[:limit_per_source])
            if not self.dense or "dense" not in self.retrievers:
                results[name] = {
                    "bm25": lexical[:limit_per_source],
                    "dense": [],
                    "rrf": lexical[:limit_per_source],
                }
                continue

            dense_index = self.dense_indexes[name]
            with operation("search", "Dense retrieval", provider=name, query=search_text,
                           filters=parameters, limit=limit_per_source, model=dense_index.model_name,
                           similarity="cosine") as event:
                dense_ranked = dense_index.search(search_text, limit=len(index.movies))
                dense_hits = [
                    (score, movie) for score, movie in dense_ranked
                    if (show_promos or not is_promotional_clip(movie))
                    and all(matches(movie, spec, value) for spec, value in filters)
                ]
                event.update(candidates=len(dense_ranked), matched=len(dense_hits))
                search_results(event, dense_hits[:limit_per_source])
            if dense_only:
                hybrid = dense_hits[:limit_per_source]
            else:
                with operation("rank", "Reciprocal rank fusion", provider=name, query=search_text,
                               limit=limit_per_source, weights=weights, k=RRF_K) as event:
                    hybrid = reciprocal_rank_fusion(
                        lexical, dense_hits, k=RRF_K, limit=limit_per_source,
                        weights=[weights["bm25"], weights["dense"]], query=search_text,
                    )
                    search_results(event, hybrid)
            results[name] = {
                "bm25": lexical[:limit_per_source],
                "dense": dense_hits[:limit_per_source],
                "rrf": hybrid,
            }
            if search_text:
                # Record similarity and keyword rank for inspection.
                cosine = {movie["uid"]: score for score, movie in dense_ranked}
                keyword = {movie["uid"]: rank for rank, (_s, movie) in enumerate(lexical, start=1)}
                results[name]["relevance"] = {
                    movie["uid"]: {"cosine": cosine.get(movie["uid"]), "keyword": keyword.get(movie["uid"])}
                    for _score, movie in hybrid
                }
            if filters and dense_only:
                results[name]["before"] = [(score, movie) for score, movie in dense_ranked
                                           if show_promos or not is_promotional_clip(movie)][:limit_per_source]
            elif filters:
                # the same search without the requirements, so the page can show
                # what the filters removed (retrieval/explain.py filter_view)
                words_only = [(spec, value) for spec, value in searchable if spec.get("mode") == "search"]
                unfiltered = run_query(index, words_only, limit=len(index.movies))
                if not show_promos:
                    unfiltered = [(score, movie) for score, movie in unfiltered if not is_promotional_clip(movie)]
                    dense_ranked = [(score, movie) for score, movie in dense_ranked if not is_promotional_clip(movie)]
                results[name]["before"] = reciprocal_rank_fusion(
                    unfiltered, dense_ranked, k=RRF_K, limit=limit_per_source,
                    weights=[weights["bm25"], weights["dense"]], query=search_text,
                ) if dense_ranked else unfiltered[:limit_per_source]
        if include_live:
            guide = self._search_live(
                [({"mode": "live"}, "now"), *searchable],
                limit_per_source, requested_sources, topic_only=True,
            )
            for name, hits in guide.items():
                if hits:
                    results[name]["bm25"] = reciprocal_rank_fusion(
                        results[name]["bm25"], hits, k=RRF_K, limit=limit_per_source,
                    )
                    results[name]["rrf"] = reciprocal_rank_fusion(
                        results[name]["rrf"], hits, k=RRF_K, limit=limit_per_source,
                    )
        return results

    def filter_funnel(self, filters, source_constraints=None):
        """Per broadcaster: how the router's constraints narrowed its catalogue or guide.

        Only counts; the search itself is unchanged (retrieval/explain.py).
        """
        from retrieval.explain import constraints, funnel

        filters = {key: value for key, value in (filters or {}).items() if key != "source"}
        if not constraints(filters):
            return {}
        requested = source_constraints or []
        requested = {str(s).casefold() for s in ([requested] if isinstance(requested, str) else requested)}
        result = {}
        for name, index in self.indexes.items():
            if requested and name.casefold() not in requested:
                continue
            if "live" in filters:
                from data.psm.live import GUIDE

                psm = SOURCES[name].get("psm")
                records, label = (GUIDE.records(psm) if psm else []), "programmes in the guide"
            else:
                records, label = index.movies, "programmes in the catalogue"
            result[name] = funnel(records, filters, label)
        return result

    def _programme_rankings(self, title, limit, requested_sources, *, show_promos=False, filters=()):
        from data.psm.live import GUIDE

        requested = programme_title_variants(title) - {""}

        def matches_title(record):
            variants = programme_title_variants(record.get("title") or "")
            return any(value == term or value.startswith(term + " ") for term in requested for value in variants)

        now = clock.now()

        def airing_order(hit):
            start = to_time(hit[1].get("start_time")) or now
            end = to_time(hit[1].get("end_time")) or start
            return (end <= now, -start.timestamp() if end <= now else start.timestamp())

        results = {}
        for name, index in self.indexes.items():
            hits = []
            if not requested_sources or name.casefold() in requested_sources:
                with operation("search", "Catalogue title lookup", provider=name, query=title,
                               limit=limit) as event:
                    catalogue = [(1.0, movie) for movie in index.movies
                                 if matches_title(movie) and (show_promos or not is_promotional_clip(movie))
                                 and all(matches(movie, spec, value) for spec, value in filters)]
                    event.update(candidates=len(index.movies), matched=len(catalogue))
                    search_results(event, catalogue[:limit])
                psm = SOURCES[name].get("psm")
                airings = []
                if psm:
                    with operation("search", "Guide title lookup", provider=name, query=title,
                                   limit=limit) as event:
                        guide = GUIDE.records(psm)
                        airings = [
                            (1.0, dict(movie, uid=f"{name}:live-{number}"))
                            for number, movie in enumerate(guide, start=1) if matches_title(movie)
                            and all(matches(movie, spec, value) for spec, value in filters)
                        ]
                        airings.sort(key=airing_order)
                        event.update(candidates=len(guide), matched=len(airings))
                        search_results(event, airings[:limit])
                hits = catalogue + airings
            results[name] = {"bm25": hits[:limit], "dense": [], "rrf": hits[:limit]}
        return results

    def _search_live(self, searchable, limit_per_source, requested_sources, now=None, *, topic_only=False):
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
        from models.router_rules import FOOTBALL_TOPIC

        when = next(value for spec, value in searchable if spec.get("mode") == "live")
        channel_values = [value for spec, value in searchable if spec.get("field") == "channel"]
        wanted = resolve_channels(channel_values) if channel_values else None
        search_text = " ".join(value for spec, value in searchable if spec.get("mode") == "search")
        semantic_text = search_text
        football = FOOTBALL_TOPIC.search(search_text)
        if football:
            search_text += " football soccer futbol fútbol fußball fussball fodbold"
        # Guide metadata is mostly Catalan or German. Expand this common
        # English topic without turning a mixed search into an unfiltered guide.
        if re.search(r"\b(?:nature|natural|wildlife)\b", search_text, re.I):
            search_text += " natura naturalesa natur tierwelt wildtiere wildlife"
        if search_text.casefold() in {"sport", "sports"}:
            search_text += " esport esports deporte deportes futbol fútbol futsal fußball handbol handball bàsquet basketball"
        filters = [
            (spec, value) for spec, value in searchable
            if spec.get("mode") not in ("search", "live")
            # a known channel is matched by its aliases, an unknown one by its text
            and not (spec.get("field") == "channel" and wanted)
        ]
        now = now or clock.now()
        window = live_window(when, now)
        if window is None:
            return {name: [] for name in self.indexes}
        window_start, window_end = window
        moment = window_end is not None and window_start == window_end

        results = {name: [] for name in self.indexes}
        for name in self.indexes:
            if requested_sources and name.casefold() not in requested_sources:
                continue
            psm = SOURCES[name].get("psm")
            if not psm:
                continue
            with operation(
                "search", "Programme guide", provider=name, query=search_text, limit=limit_per_source,
                filters=search_parameters(
                    (spec, value) for spec, value in searchable if spec.get("mode") != "search"
                ),
                window_start=window_start.isoformat(),
                window_end=window_end.isoformat() if window_end else None,
            ) as event:
                order = {channel: i for i, channel in enumerate(channels(psm))}
                guide = GUIDE.records(psm)
                hits = [
                    dict(record, uid=f"{name}:live-{number}")
                    for number, record in enumerate(guide, start=1)
                    if (not wanted or (psm, record["channel"]) in wanted)
                    and on_air(record, when, now)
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
                    if getattr(self, "dense", False) and hits:
                        # The guide changes regularly: index the already time- and
                        # channel-filtered airings in memory, never a stale disk cache.
                        encoder = self.dense_indexes[name]._load_encoder()
                        dense = BGERetriever(
                            hits, model_name=self.dense_model or DEFAULT_MODEL, encoder=encoder
                        ).search(semantic_text)
                        ranked = reciprocal_rank_fusion(
                            matched, dense, k=RRF_K, weights=[mode_weights("live")["bm25"], mode_weights("live")["dense"]], query=search_text
                        )
                    else:
                        first = {id(record) for _, record in matched}
                        ranked = matched if topic_only else matched + [pair for pair in ranked if id(pair[1]) not in first]
                results[name] = ranked[:limit_per_source]
                event.update(candidates=len(guide), matched=len(ranked))
                search_results(event, results[name])
        return results


__all__ = ["BM25Search"]
