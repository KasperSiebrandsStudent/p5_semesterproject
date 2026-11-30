"""Prompt and routing corrections used by the baseline router."""

import re

from config import load_yaml
from models.query_builder import NUMBER, live_window, normalize_live_time, parse_limit
from models.tool import LLM_ANSWER, SEARCH_DB

PSM_SOURCES = load_yaml("psm.yaml")["sources"]

ROUTER_SYSTEM_PROMPT = (
    "You are a router for a movie assistant. Pick exactly one tool for the user's message.\n"
    f"- Use {SEARCH_DB} when the user wants movie recommendations, wants to find a movie, "
    "asks about movies by genre, plot, actor, director, or year, or asks what is on "
    "TV now, next, tonight or at a time (the TV programme guide is searched too).\n"
    f"- Use {LLM_ANSWER} for everything else: greetings, questions about you, small talk, "
    "general questions that do not need the database, and questions about the results "
    "already shown (why one is first, ranked lower, or missing).\n"
    "For search_db, keep the user's broad request in query, then add structured fields "
    "as constraints: use title for a named movie, cast for a named "
    "actor, genres for a genre, keywords for an additional topic, and query for the "
    "remaining broad topic. The query is optional when fields fully describe the request. "
    "When the user names a broadcaster or catalogue organization, set source to that "
    "organization so retrieval can search only that source. Add fields only when the "
    "user states them: source, genres, director, cast, releaseDate (earliest year), "
    "rating (minimum numeric score), age_rating (the broadcaster's original age label), "
    "audio_language, subtitle_language, and keywords. Never convert an age rating into "
    "a numeric movie rating or infer an age label. For live TV, set live to when the user "
    "asks about: 'now', 'next', 'today', 'tonight', 'tomorrow' or a time such as '20:00'; "
    "channel when the user names a channel, and source when the user names a broadcaster.\n"
    "Examples:\n"
    "- 'I want to watch a movie about boats' -> search_db with query 'boats'\n"
    "- 'I want to watch Titanic' -> search_db with title 'Titanic'\n"
    "- 'a nature documentary with David Attenborough' -> search_db with "
    "query 'nature documentary', cast 'David Attenborough', genres 'documentary', "
    "keywords 'nature' (the broad query may overlap with a structured constraint)\n"
    "- 'Mission Impossible with Tom Cruise, rating 3+, with a train' -> search_db with "
    "title 'Mission Impossible', cast 'Tom Cruise', rating '>3', keywords 'train'\n"
    "- 'a thriller with Tom Cruise from after 2010' -> search_db with query 'thriller', "
    "cast 'Tom Cruise', releaseDate '2010'\n"
    "- 'movies with Tom Hanks' -> search_db with cast 'Tom Hanks'\n"
    "- '3Cat stand-up comedy' -> search_db with source '3cat' and query 'stand-up comedy'\n"
    "- 'who are you?' -> llm_answer\n"
    "- 'hi' -> llm_answer\n"
    "- 'why is number 3 in the list not the first?' -> llm_answer\n"
    "- 'why did you not show Tatort?' -> llm_answer\n"
    "- 'what is on ARD right now?' -> search_db with source 'ARD', live 'now'\n"
    "- 'what is on tagesschau24 now?' -> search_db with channel 'tagesschau24', live 'now'\n"
    "- 'what comes on Das Erste next?' -> search_db with channel 'Das Erste', live 'next'\n"
    "- 'is there news on TV3 tonight?' -> search_db with channel 'TV3', live 'tonight', "
    "query 'news'\n"
    "- 'what is on 3sat at 20:15?' -> search_db with channel '3sat', live '20:15'\n"
)

# Clear movie-request words. If one appears and the model did not pick
# search_db, the router searches anyway.
MOVIE_HINTS = re.compile(
    r"\b(movies?|films?|watch|recommend\w*|actors?|actress|directors?|"
    r"thrillers?|comed(?:y|ies)|horror|documentar(?:y|ies)|series|"
    r"called|titled|named)\b",
    re.IGNORECASE,
)

# A question about the results of an earlier answer: why one was ranked, shown
# or left out. It goes to the direct answer, which has the search details of the
# earlier turns, so the movie words or times in it must not force a new search.
RESULT_QUESTION = re.compile(
    r"^\W*(?:why|how come|hvorfor|hvordan kan det|warum|wieso|weshalb|per qu[eè]|perqu[eè]|por qu[eé])\b"
    r".*\b(?:number|no\.?|nummer|nr\.?|n[uú]mero|n[uú]m\.?|#)\s*\d"
    r"|^\W*(?:why|how come|hvorfor|hvordan kan det|warum|wieso|weshalb|per qu[eè]|perqu[eè]|por qu[eé])\b.*\b(?:"
    r"first|second|third|last|top|rank\w*|order|list|shown?|showed|left out|removed|missing|included|higher|lower|"
    r"above|below|pick\w*|chose|chosen|recommend\w*|"
    r"først\w*|øverst|sidst|anden|tredje|rangere\w*|rækkefølge\w*|liste\w*|vist|udeladt|fjernet|med i|højere|lavere|valgt\w*|anbefal\w*|"
    r"erste\w*|zuerst|oben|unten|zweite\w*|dritte\w*|letzte\w*|reihenfolge|liste|gezeigt|entfernt|fehlt|höher|niedriger|gewählt|empfohlen|"
    r"primer\w*|segon\w*|tercer\w*|últim\w*|ordre|llista|mostra\w*|elimina\w*|falta|més amunt|més avall|tria\w*|recomana\w*"
    r")\b",
    re.IGNORECASE,
)


def is_result_question(question):
    """True for a question about why earlier results came out as they did."""
    return bool(RESULT_QUESTION.search((question or "").strip()))


NON_SEARCH_QUESTION = re.compile(
    r"^(?:who|what|where|when|why|how)\b.*\?$|"
    r"^(?:who are you|what can you do)\??$",
    re.IGNORECASE,
)
GREETING_RE = re.compile(
    r"^(?:hi|hello|hey|hej|hallo|good morning|good evening|"
    r"thanks|thank you)\b[!.?]*$",
    re.IGNORECASE,
)
TITLE_RE = re.compile(
    r"\b(?:called|titled|named)\s+(.+?)(?:[.!?]|$)",
    re.IGNORECASE,
)

# A rating limit in the user's text, e.g. "rating above 3", "rated at least 3.5",
# "a score over 2.5", "rating 4 or more". parse_limit() reads the operator.
RATING_RE = re.compile(
    rf"\b(?:rating|rated|score|scored)\b[^\d]{{0,25}}?{NUMBER}"
    r"(?:\s*(?:or more|or higher|or less|or lower|\+))?",
    re.IGNORECASE,
)


def _clean(text):
    """Normalize query text without assuming a particular language."""
    words = re.findall(r"\w+", (text or "").lower())
    return " ".join(words)


def _has_grounded_search_values(decision, user_query):
    """Reject tool arguments that are unrelated to the user's message."""
    values = [decision.get("query", "")]
    values.extend((decision.get("filters") or {}).values())
    user_words = set(re.findall(r"\w+", user_query.casefold()))
    value_words = set(
        word
        for value in values
        for word in re.findall(r"\w+", str(value).casefold())
    )
    return bool(user_words & value_words)


def _looks_like_catalog_lookup(query):
    """Treat a short non-conversational phrase as a title/name lookup."""
    text = (query or "").strip()
    words = re.findall(r"\w+", text)
    return (
        1 <= len(words) <= 5
        and not NON_SEARCH_QUESTION.match(text)
        and not GREETING_RE.match(text)
        and not text.endswith("?")
    )


CAST_RE = re.compile(
    r"\b(with|starring|featuring|played by)\s+"
    r"(.+?)(?=\s+\b(?:from|before|after|in|released|made|rated|rating|"
    r"about)\b|[.!?;]|$)",
    re.IGNORECASE,
)


def _extract_casts(text):
    """Extract multi-word actor names introduced by a cast-related phrase."""
    match = CAST_RE.search(text or "")
    if not match:
        return []
    candidates = re.split(r"\s+(?:and|&)\s+|,\s*", match.group(2), flags=re.I)
    values = []
    for candidate in candidates:
        value = re.sub(r"\s+", " ", candidate).strip()
        words = re.findall(r"[^\W\d_]+", value)
        if len(words) < 2 or any(character.isdigit() for character in value):
            continue
        if match.group(1).casefold() == "with" and sum(word[0].isupper() for word in words) < 2:
            continue
        values.append(value)
    return values


def _apply_title(decision, query):
    """Move an explicitly introduced movie title into the title field."""
    if decision["tool"] != SEARCH_DB or "title" in decision["filters"]:
        return decision
    match = TITLE_RE.search(query or "")
    if not match:
        return decision
    title = re.sub(r"\s+", " ", match.group(1)).strip(" ,")
    if not title:
        return decision
    decision["query"] = ""
    decision["filters"]["title"] = title
    return decision


def _extract_rating(text):
    """Find a rating limit in the text.

    Returns the limit as a filter value (e.g. ">3") and the text without it,
    or (None, text) if there is no rating limit.
    """
    match = next(
        (
            candidate for candidate in RATING_RE.finditer(text or "")
            if not re.search(r"\bage[ -]+$", (text or "")[:candidate.start()], re.IGNORECASE)
        ),
        None,
    )
    if not match:
        return None, text
    operator, limit = parse_limit(match.group(0))
    rest = text[:match.start()] + " " + text[match.end():]
    return f"{operator}{limit:g}", rest


def _apply_rating(decision, query):
    """Move a rating limit in the user's query from the search text to the rating filter.

    The router model does not always fill the rating argument, and then
    "rating above 3" ends up as BM25 words. The limit is read from the user's
    own text so the database filter enforces it, whatever the model returned.
    """
    if decision["tool"] != SEARCH_DB:
        return decision

    rating, _ = _extract_rating(query)
    if rating is None:
        return decision

    _, rest = _extract_rating(decision["query"])
    rest = _clean(rest)
    rest = re.sub(r"^i (?:want|would like) to watch (?:a )?(?:movie|film) about ", "", rest)
    decision["query"] = re.sub(r"\s+with$", "", rest)
    decision["filters"]["rating"] = rating
    return decision


def _apply_cast(decision, query):
    """Move explicitly named actors from free text into the cast filter."""
    if decision["tool"] != SEARCH_DB:
        return decision

    casts = _extract_casts(query)
    existing = decision["filters"].get("cast")
    if existing:
        casts = [existing] + [cast for cast in casts if cast.casefold() != str(existing).casefold()]
    if not casts:
        return decision

    for cast in casts:
        decision["query"] = re.sub(re.escape(cast), " ", decision.get("query", ""), flags=re.I)
    decision["filters"]["cast"] = casts[0] if len(casts) == 1 else casts
    for key in ("keywords",):
        value = decision["filters"].get(key)
        if value:
            for cast in casts:
                value = re.sub(re.escape(cast), " ", str(value), flags=re.I)
            value = _clean(value)
            if value:
                decision["filters"][key] = value
            else:
                decision["filters"].pop(key)
    decision["query"] = _clean(decision["query"])
    return decision


GUIDE_INTENT = re.compile(
    r"\b(?:live(?![- ]action)|on air|what(?:'s| is) on|(?:what|which) channel|programme guide|"
    r"on (?:the )?(?:tv|telly|television)|on tv|tv (?:tonight|today|tomorrow|now)|"
    r"im fernsehen|i (?:fjernsynet|tv)|a la (?:tele|televisió)|"
    r"was läuft|was kommt auf|hvad sender de|hvad er der på|què fan)\b",
    re.I,
)
GUIDE_PERIODS = {
    "tomorrow": "tomorrow", "tonight": "tonight", "today": "today", "next": "next", "now": "now",
    "this evening": "tonight", "morgen": "tomorrow", "heute abend": "tonight", "jetzt": "now",
    "i morgen": "tomorrow", "i aften": "tonight", "lige nu": "now",
    "demà": "tomorrow", "aquesta nit": "tonight", "ara mateix": "now",
}
GUIDE_PERIOD = re.compile(
    r"\b(?:" + "|".join(GUIDE_PERIODS) + r")\b", re.I,
)
ON_DEMAND = re.compile(r"\bon[ -]demand\b", re.I)
LIVE_ACTION = re.compile(r"\blive[ -]action\b", re.I)
FOOTBALL_TOPIC = re.compile(r"\b(?:footbal|football|soccer|futbol|fútbol|fußball|fussball|fodbold)\b", re.I)
GUIDE_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})?)?\b", re.I)
# Outside a guide timestamp, keep a separately named year or a release
# reference such as "released last year" as evidence for a release filter.
RELEASE_REFERENCE = re.compile(
    r"(?<!\d)\d{4}(?!\d)|\b(?:years?|år|jahr\w*|anys?|releas\w*|udgiv\w*|udkom\w*|"
    r"erschien\w*|erscheinungsjahr|veröffentlicht\w*|estren\w*|premier\w*)\b", re.I,
)
GUIDE_CLOCK = re.compile(
    r"\b(?:(?:at|klokken|kl\.?|um|a les|à)\s+"
    r"(?:\d{4}(?:\s*(?:hours?|hrs?))?|\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|uhr|h)?)"
    r"|\d{1,2}:\d{2}(?:\s*(?:am|pm))?|\d{1,2}\s*(?:am|pm))"
    r"(?![\w:]|\.\d|\s*(?:minutes?|mins?)\b)",
    re.I,
)


def _guide_intent(question):
    return GUIDE_INTENT.search(question) or (
        FOOTBALL_TOPIC.search(question) and GUIDE_PERIOD.search(question)
    )


def apply_scope(decision, question, *, use_guide=True):
    """Ground guide time and scope against the question for either router."""
    from data.psm.live import channel_in_question, channel_mentioned, resolve_channels

    filters = decision["filters"]
    channel_value = filters.pop("channel", None)
    proposed_source = str(filters.pop("source", "")).casefold()
    if channel_value and channel_mentioned(channel_value, question):
        filters["channel"] = channel_value
    guide_intent = _guide_intent(question) and not ON_DEMAND.search(question)

    sources = {
        source for source, config in PSM_SOURCES.items()
        if any(
            (not guide_intent or alias == source or not resolve_channels(alias))
            and re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", question, re.I)
            for alias in (source, *config.get("query_aliases", ()))
        )
    }
    if len(sources) == 1:
        filters["source"] = sources.pop()

    proposed = filters.pop("live", None)
    if not use_guide or ON_DEMAND.search(question):
        return

    # A source-only call for ZDF covers all its channels. A separate channel
    # name (e.g. ZDFinfo) or an explicit "channel ZDF" can still narrow it.
    source_only = proposed_source if proposed_source == filters.get("source") and not filters.get("channel") else None
    channel = channel_in_question(question, source_only=source_only) or filters.get("channel")
    period_match = GUIDE_PERIOD.search(question)
    period = GUIDE_PERIODS[period_match[0].casefold()] if period_match else None
    date = GUIDE_DATE.search(question)
    clock = GUIDE_CLOCK.search(question)
    # the router's own live proposal is kept when the question names a time for it
    grounded = proposed and (period or clock or date)
    if not guide_intent and not grounded and not (
        (channel and (period or clock or date or proposed)) or ("source" in filters and proposed)
    ):
        # A model-produced canonical time may come from a language not covered
        # by the hand-written phrase list. Keep valid values in that case.
        if proposed and not LIVE_ACTION.search(question) and live_window(proposed) is not None:
            filters["live"] = normalize_live_time(proposed)
        return

    if date:
        value = date[0]
        if len(value) == 10 and clock:
            value += "T" + normalize_live_time(clock.group().strip())
        if "releaseDate" in filters and not RELEASE_REFERENCE.search(GUIDE_DATE.sub(" ", question)):
            filters.pop("releaseDate")
    elif clock:
        value = clock.group().strip()
        if period in {"tonight", "tomorrow", "today"}:
            value = f"{period} {value}"
    elif period:
        value = period
    else:
        value = proposed if proposed and live_window(proposed) is not None else "now"

    filters["live"] = normalize_live_time(value)
    if FOOTBALL_TOPIC.search(question):
        # Keep the explicit topic even if the router dropped it or copied the typo.
        decision["query"] = FOOTBALL_TOPIC.sub("football", decision.get("query", ""))
        if not any(
            FOOTBALL_TOPIC.search(str(text))
            for text in (decision["query"], filters.get("title", ""), filters.get("keywords", ""))
        ):
            decision["query"] = f"{decision['query']} football".strip()
    if channel and "channel" not in filters:
        filters["channel"] = channel


def apply_rules(decision, query):
    parsed_ok = decision is not None
    if (
        decision is not None
        and decision["tool"] == SEARCH_DB
        and not _has_grounded_search_values(decision, query)
    ):
        decision = None
        parsed_ok = False

    if decision is None:
        decision = {"tool": LLM_ANSWER}

    overridden = False
    title_like = (
        bool(re.search(r"\d", query))
        or bool(re.search(r"\b(?:called|titled|named)\b", query, re.I))
    )
    if (
        (MOVIE_HINTS.search(query) or title_like or _looks_like_catalog_lookup(query))
        and not NON_SEARCH_QUESTION.match(query.strip())
        and not is_result_question(query)
        and decision["tool"] != SEARCH_DB
    ):
        decision = {
            "tool": SEARCH_DB,
            "query": _clean(query) or query.strip(),
            "filters": {},
        }
        overridden = True

    if decision["tool"] == SEARCH_DB and not decision["query"] and not decision["filters"]:
        decision["query"] = _clean(query) or query.strip()

    decision = _apply_rating(decision, query)
    decision = _apply_cast(decision, query)
    decision = _apply_title(decision, query)

    return decision, parsed_ok, overridden
