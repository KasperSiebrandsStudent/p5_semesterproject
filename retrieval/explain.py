"""Plain explanations of a search, for the chat page and the no-results answer.

Three things a user can ask about a search, answered from what the pipeline
actually did (nothing here changes the search):

    constraints()   what the router asked for, besides the search text
    funnel()        how many programmes each constraint left, and how many more
                    would match if one constraint were dropped
    checks()        which constraints one shown programme meets, with its value
    why()           where a programme ranked in keyword and meaning search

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
BROADCASTERS = {"ard": "ARD", "3cat": "3Cat"}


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


def why(uid, ranks, title_match=False, live=False, searched_words=True):
    """Where a programme ranked in each search, as data for the page.

    Without search words nothing was matched on words or meaning: the list is
    the programmes that meet the requirements, in catalogue order.
    """
    own = (ranks or {}).get(uid) or {} if searched_words else {}
    return {"bm25": own.get("bm25"), "dense": own.get("dense"), "title_match": bool(title_match),
            "guide": bool(live), "requirements_only": not searched_words}


def branch_ranks(per_source_rankings):
    """{uid: {"bm25": rank, "dense": rank}} from each broadcaster's own lists."""
    ranks = {}
    for branches in (per_source_rankings or {}).values():
        for method in ("bm25", "dense"):
            for rank, (_score, movie) in enumerate(branches.get(method) or [], start=1):
                ranks.setdefault(movie["uid"], {}).setdefault(method, rank)
    return ranks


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


__all__ = ["LABELS", "answer_metrics", "constraint_rules", "branch_ranks", "checks", "constraints", "funnel", "merge_funnels",
           "no_results_message", "wanted", "why"]
