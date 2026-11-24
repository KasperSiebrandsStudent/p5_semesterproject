"""Plain explanations of a search, for the chat page and the no-results answer.

Three things a user can ask about a search, answered from what the pipeline
actually did (nothing here changes the search):

    constraints()   what the router asked for, besides the search text
    funnel()        how many programmes each constraint left, and how many more
                    would match if one constraint were dropped
    checks()        which constraints one shown programme meets, with its value
    why()           where a programme ranked in keyword and meaning search, and
                    which of the searched words it contains (exact matches)

The field names are the router's (models/movie_query_template.xml); LABELS
gives each a name a user understands.
"""

from models.query_builder import load_template, matches, on_air, to_number

TEMPLATE = load_template()

# text the user searched with, not a constraint a programme meets or fails
SEARCH_FIELDS = {name for name, spec in TEMPLATE.items() if spec.get("mode") == "search"} | {"query"}

LABELS = {
    "source": "broadcaster", "audio_language": "audio", "subtitle_language": "subtitles",
    "max_duration_minutes": "length", "age_rating": "age rating", "rating": "rating",
    "releaseDate": "year", "director": "director", "cast": "cast", "channel": "channel",
    "live": "on air",
}
LANGUAGES = {"de": "German", "ca": "Catalan", "en": "English", "da": "Danish", "es": "Spanish", "fr": "French"}
BROADCASTERS = {"zdf": "ZDF", "ard": "ARD", "3cat": "3Cat"}


def wanted(field, value):
    """What a constraint asks for, in words: "at most 30 min", "German audio"."""
    if field == "source":
        return BROADCASTERS.get(str(value).casefold(), str(value))
    if field == "max_duration_minutes":
        return f"at most {value} min"
    if field in ("audio_language", "subtitle_language"):
        name = LANGUAGES.get(str(value).casefold(), str(value))
        return f"{name} {'audio' if field == 'audio_language' else 'subtitles'}"
    if field == "releaseDate":
        return f"from {value} on"
    if field == "rating":
        text = str(value).strip()
        return f"rating {text}" if text[:1] in "<>=" else f"rating at least {text}"
    if field == "live":
        return {"now": "on air now", "next": "on next", "today": "on today", "tonight": "on tonight",
                "tomorrow": "on tomorrow"}.get(str(value).casefold(), f"on air at {value}")
    if field == "channel":
        return f"on {value}"
    if field == "age_rating":
        return f"age rating {value}"
    return f"{LABELS.get(field, field)} {value}"


def constraints(filters):
    """The router's filters that a programme can meet or fail, in order."""
    return [
        {"field": field, "value": value, "label": LABELS.get(field, field), "wanted": wanted(field, value)}
        for field, value in (filters or {}).items()
        if field not in SEARCH_FIELDS and value not in (None, "", [])
    ]


def _spec(field):
    return TEMPLATE.get(field)


def _meets(movie, field, value):
    if field == "source":
        return str(movie.get("source") or "").casefold() == str(value).casefold()
    if field == "live":
        return on_air(movie, value)
    spec = _spec(field)
    return True if spec is None else matches(movie, spec, value)


def actual(movie, field):
    """The programme's own value for a constraint, in words, or None when it has none."""
    if field == "source":
        return BROADCASTERS.get(str(movie.get("source") or "").casefold(), movie.get("source"))
    if field == "max_duration_minutes":
        seconds = to_number(movie.get("duration"))
        return f"{round(seconds / 60)} min" if seconds else None
    if field in ("audio_language", "subtitle_language"):
        codes = movie.get("audio_languages" if field == "audio_language" else "subtitle_languages") or []
        return ", ".join(LANGUAGES.get(str(code).casefold(), str(code)) for code in codes) or None
    if field == "live":
        return movie.get("start_time")
    spec = _spec(field)
    value = movie.get(spec.get("field")) if spec is not None else movie.get(field)
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(item) for item in value)
    return value or None


def checks(movie, filters):
    """For one programme: each constraint, whether it is met, and the programme's value."""
    return [
        dict(item, ok=_meets(movie, item["field"], item["value"]), actual=actual(movie, item["field"]))
        for item in constraints(filters)
    ]


def funnel(records, filters, total_label=None):
    """How the constraints narrowed a set of programmes.

    steps:  after each constraint, in order, how many were left
    relax:  for each constraint, how many fail only that one, i.e. how many
            more would match if it were dropped
    """
    items = constraints(filters)
    if not items:
        return None
    failed = [[item["field"] for item in items if not _meets(record, item["field"], item["value"])]
              for record in records]
    steps, left = [], len(records)
    for i, item in enumerate(items):
        applied = {earlier["field"] for earlier in items[:i + 1]}
        left = sum(1 for fails in failed if not applied & set(fails))
        steps.append(dict(item, remaining=left))
    relax = [dict(item, would_match=sum(1 for fails in failed if fails == [item["field"]]))
             for item in items]
    return {"total": len(records), "label": total_label, "steps": steps, "matched": left, "relax": relax}


def merge_funnels(per_source):
    """One funnel over several broadcasters: the counts added up."""
    funnels = [f for f in (per_source or {}).values() if f]
    if not funnels:
        return None
    first = funnels[0]
    return {
        "total": sum(f["total"] for f in funnels),
        "label": first.get("label"),
        "matched": sum(f["matched"] for f in funnels),
        "steps": [dict(step, remaining=sum(f["steps"][i]["remaining"] for f in funnels))
                  for i, step in enumerate(first["steps"])],
        "relax": [dict(item, would_match=sum(f["relax"][i]["would_match"] for f in funnels))
                  for i, item in enumerate(first["relax"])],
        "sources": {name: {"total": f["total"], "matched": f["matched"]} for name, f in per_source.items() if f},
    }


def no_results_message(merged, search_text=None):
    """The answer when nothing met every constraint: what removed the programmes, and what to drop."""
    if not merged or not merged["steps"] or not merged["total"]:
        return ("I couldn't find any programmes that match your request. "
                "Let me know if there's anything else I can help you find.")
    asked = ", ".join(step["wanted"] for step in merged["steps"])
    if merged["matched"]:
        # the constraints left programmes, but none of them matched the words
        return (f"{merged['matched']} programme{'s' if merged['matched'] != 1 else ''} meet your requirements "
                f"({asked}), but none of them matched \"{search_text or 'your words'}\". "
                "Try other words, or ask without them to see all of them.")
    stop = next((step for step in merged["steps"] if step["remaining"] == 0), merged["steps"][-1])
    lines = [f"No programme met all of your requirements ({asked}).",
             f"Of {merged['total']} programmes searched, none were left after \"{stop['wanted']}\"."]
    options = sorted((r for r in merged["relax"] if r["would_match"]), key=lambda r: -r["would_match"])
    if options:
        best = options[0]
        lines.append(f"Without \"{best['wanted']}\", {best['would_match']} "
                     f"programme{'s' if best['would_match'] != 1 else ''} would match. "
                     "Ask again without it if that is fine.")
    return " ".join(lines)


FIELD_LABELS = {"title": "title", "director": "director", "cast": "cast", "genres": "genre",
                "keywords": "keywords", "description": "description"}


def matched_words(movie, text):
    """Which searched words a programme contains, per field: the exact matches keyword search scored.

    Uses the tokenizer and the fields of keyword search (retrieval/bm25_core.py),
    best weighted field first. Words of one or two letters ("de", "la") are left
    out: they match almost everything and explain nothing.
    """
    from retrieval.bm25_core import field_text, has_method, load_field_config, tokenize

    wanted = [token for token in dict.fromkeys(tokenize(text or "")) if len(token) > 2]
    if not wanted:
        return []
    fields = sorted(((name, float(cfg.get("weight", 1.0))) for name, cfg in load_field_config().items()
                     if has_method(cfg, "bm25")), key=lambda item: -item[1])
    found, seen = [], set()
    for name, _weight in fields:
        own = set(tokenize(field_text(movie, name)))
        words = [token for token in wanted if token in own and token not in seen]
        if words:
            seen.update(words)
            found.append({"field": name, "label": FIELD_LABELS.get(name, name), "words": words})
    return found


def why(uid, ranks, title_match=False, live=False, searched_words=True, words=None, cosine=None):
    """Where a programme ranked in each search, as data for the page.

    words:  the searched words the programme contains, per field (matched_words)
    cosine: how close it is in meaning to the question (BGE-M3), when measured

    Without search words nothing was matched on words or meaning: the list is
    the programmes that meet the requirements, in catalogue order.
    """
    own = (ranks or {}).get(uid) or {} if searched_words else {}
    return {"bm25": own.get("bm25"), "dense": own.get("dense"), "title_match": bool(title_match),
            "guide": bool(live), "requirements_only": not searched_words,
            "words": (words or []) if searched_words else [],
            "cosine": None if cosine is None or not searched_words else round(float(cosine), 3)}


def weighing(merged, ranks):
    """How the final list splits by what found each programme: words, meaning or both."""
    counts = {"both": 0, "words": 0, "meaning": 0, "other": 0}
    for row in merged or []:
        own = (ranks or {}).get(row.get("uid")) or {}
        key = ("both" if own.get("bm25") and own.get("dense") else "words" if own.get("bm25")
               else "meaning" if own.get("dense") else "other")
        counts[key] += 1
    return counts


def branch_ranks(per_source_rankings):
    """{uid: {"bm25": rank, "dense": rank, "rrf": rank, "title", "source"}} from each broadcaster's own lists.

    The ranks are the ones the fusion used: within one broadcaster.
    """
    ranks = {}
    for source, branches in (per_source_rankings or {}).items():
        for method in ("bm25", "dense", "rrf"):
            for rank, (_score, movie) in enumerate(branches.get(method) or [], start=1):
                row = ranks.setdefault(movie["uid"], {"title": movie.get("title"), "source": source})
                row.setdefault(method, rank)
    return ranks


def _interleave(per_source, key, limit):
    """One list over the broadcasters: first places first, then second places, ..."""
    rows = [(rank, order, source, movie)
            for order, (source, branches) in enumerate((per_source or {}).items())
            for rank, (_score, movie) in enumerate(branches.get(key) or [], start=1)]
    return [(source, rank, movie) for rank, _order, source, movie in sorted(rows, key=lambda r: r[:2])][:limit]


def filter_view(per_source_rankings, filters, limit=10):
    """Before and after the requirements, for the Filter step of the page.

    before: the best programmes of the same search without requirements, each
            kept or removed, and for a removed one the requirements it fails
    after:  the best programmes that meet every requirement; one that was not
            in the list before moved up because others were removed
    """
    items = [item for item in constraints(filters) if item["field"] != "source"]
    if not items or not any("before" in branches for branches in (per_source_rankings or {}).values()):
        return None
    wanted_filters = {item["field"]: item["value"] for item in items}
    before = _interleave(per_source_rankings, "before", limit)
    after = _interleave(per_source_rankings, "rrf", limit)
    before_ids = {movie["uid"]: i for i, (_s, _r, movie) in enumerate(before, start=1)}
    after_ids = {movie["uid"] for _s, _r, movie in after}
    return {
        "requirements": [item["wanted"] for item in items],
        "before": [{
            "uid": movie["uid"], "title": movie.get("title"), "source": source,
            "kept": movie["uid"] in after_ids or all(c["ok"] for c in checks(movie, wanted_filters)),
            "fails": [{"wanted": c["wanted"], "actual": c["actual"]} for c in checks(movie, wanted_filters) if not c["ok"]],
        } for source, _rank, movie in before],
        "after": [{
            "uid": movie["uid"], "title": movie.get("title"), "source": source,
            "was": before_ids.get(movie["uid"]),
        } for source, _rank, movie in after],
    }


def sort_view(entries, ranks, cited=(), weights=None, mode=None):
    """The original rankings against the new one, for the Sort step of the page.

    rows:    the programmes passed to the answer, in their final order, with
             their rank in keyword search, meaning search and the combined list
             of their broadcaster
    dropped: programmes in the top of keyword or meaning search that did not
             make the final list
    """
    final = [entry["movie"] for entry in entries or []]
    cited = set(cited or [])
    shown = {movie["uid"] for movie in final}

    def row(uid, title, source, final_rank):
        own = (ranks or {}).get(uid, {})
        return {"uid": uid, "title": title, "source": source or own.get("source"), "bm25": own.get("bm25"),
                "dense": own.get("dense"), "rrf": own.get("rrf"), "final": final_rank, "cited": uid in cited}

    rows = [row(movie["uid"], movie.get("title"), movie.get("source"), i) for i, movie in enumerate(final, start=1)]
    cut = max(len(final), 1)
    dropped = sorted(
        (row(uid, own.get("title"), own.get("source"), None) for uid, own in (ranks or {}).items()
         if uid not in shown and min(own.get("bm25") or 99, own.get("dense") or 99) <= cut),
        key=lambda r: min(r["bm25"] or 99, r["dense"] or 99),
    )[:3]  # the closest misses only
    return {"rows": rows, "dropped": dropped, "weights": weights, "mode": mode}


# The router's filters as the rules of eval/metrics.satisfies(); "live" is a
# time window, checked by on_air() instead, so it has no rule here.
def constraint_rules(filters):
    rules = {}
    for field, value in (filters or {}).items():
        if field in SEARCH_FIELDS or value in (None, "", []):
            continue
        if field == "source":
            rules["source"] = {"equals": value}
        elif field in ("audio_language", "subtitle_language"):
            rules["audio_languages" if field == "audio_language" else "subtitle_languages"] = {"equals": value}
        elif field == "max_duration_minutes" and to_number(value) is not None:
            rules["duration"] = {"max": to_number(value) * 60}
        elif field == "releaseDate" and to_number(value) is not None:
            rules["releaseDate"] = {"min": to_number(value)}
        elif field in ("age_rating", "channel", "cast", "director"):
            spec = _spec(field)
            rules[spec.get("field") if spec is not None else field] = {"contains": value}
    return rules


def answer_metrics(answer, passed, filters):
    """Two metrics of eval/metrics.py for one answer, needing no relevance grades.

    requirements: the share of the programmes passed to the answer that meet
                  every hard requirement (constraint_satisfaction)
    citations:    whether the answer cites only programmes it was given, and
                  how many of them it cites (citation_metrics)
    """
    from eval.metrics import citation_metrics, constraint_satisfaction

    rules = constraint_rules(filters)
    passed = list(passed)
    return {
        "requirements": {
            "rules": len(rules),
            "checked": len(passed),
            "share": constraint_satisfaction(passed, rules) if rules else None,
        },
        "citations": citation_metrics(answer, [movie["uid"] for movie in passed]),
    }


__all__ = ["LABELS", "answer_metrics", "constraint_rules", "filter_view", "sort_view", "branch_ranks", "checks", "constraints", "funnel", "merge_funnels",
           "matched_words", "no_results_message", "wanted", "weighing", "why"]
