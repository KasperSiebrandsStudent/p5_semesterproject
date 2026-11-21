"""Prompt and routing corrections used by the baseline router."""

import re
import math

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
    "and general questions that do not need the database.\n"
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
FOOTBALL_TOPIC = re.compile(r"\b(?:footbal|football|soccer|futbol|fútbol|fußball|fussball|fodbold)\b", re.I)
GUIDE_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})?)?\b", re.I)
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


def has_explicit_schedule(question):
    """Recognize a schedule request strongly enough to override a direct answer."""
    from data.psm.live import channel_in_question

    return bool(
        _guide_intent(question)
        and not ON_DEMAND.search(question)
        and (GUIDE_PERIOD.search(question) or GUIDE_CLOCK.search(question)
             or GUIDE_DATE.search(question) or channel_in_question(question))
    )


def apply_scope(decision, question, *, use_guide=True):
    """Ground guide time and scope against the question for either router."""
    from data.psm.live import channel_in_question, channel_mentioned, resolve_channels

    filters = decision["filters"]
    channel_value = filters.pop("channel", None)
    filters.pop("source", None)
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

    channel = channel_in_question(question) or filters.get("channel")
    period_match = GUIDE_PERIOD.search(question)
    period = GUIDE_PERIODS[period_match[0].casefold()] if period_match else None
    date = GUIDE_DATE.search(question)
    clock = GUIDE_CLOCK.search(question)
    # the router's own live proposal is kept when the question names a time for it
    grounded = proposed and (period or clock or date)
    if not guide_intent and not grounded and not (
        (channel and (period or clock or date or proposed)) or ("source" in filters and proposed)
    ):
        return

    if date:
        value = date[0]
        if len(value) == 10 and clock:
            value += "T" + normalize_live_time(clock.group().strip())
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


# A narrow safety net for explicit Danish/English subtitle requirements. This is
# shared by both routers; it does not infer a language from the programme title.
_SUBTITLE_LANGUAGES = {
    'en': r'english|engelske?', 'de': r'german|tyske?',
    'ca': r'catalan|catalanske?|katalanske?', 'da': r'danish|danske?',
    'es': r'spanish|spanske?', 'fr': r'french|franske?',
}
_LANGUAGE_NAME = '(?:' + '|'.join(_SUBTITLE_LANGUAGES.values()) + ')'
_LANGUAGE_FEATURE = re.compile(
    rf'\b(?:(?P<before>{_LANGUAGE_NAME})[\s-]+(?P<kind_before>subtitles?|undertekster|audio|lyd)'
    rf'|(?P<kind_after>subtitles?|undertekster|audio|lyd)\s+(?:in|på)\s+(?P<after>{_LANGUAGE_NAME}))\b', re.I)


def apply_subtitle_requirement(decision, question):
    """Restore one clearly requested subtitle language; leave unsupported intent alone.

    Accept with/med clauses and linked audio/subtitle clauses. Negative, optional,
    quoted, metadata-lookup and alternative-language requests are not made into
    hard positive filters. Existing audio, duration, source and query are retained.
    """
    if decision['tool'] != SEARCH_DB:
        return []
    text = re.sub(r'"[^"\n]*"|“[^”\n]*”|(?<!\w)\x27[^\x27\n]*\x27(?!\w)', ' ', question)
    title = decision.get('filters', {}).get('title')
    if title and re.search(r'subtitles?|undertekster', str(title), re.I):
        text = re.sub(re.escape(str(title)), ' ', text, flags=re.I)
    if re.search(r'\b(?:if possible|preferably|ideally|optional|helst|hvis muligt|om muligt|valgfri)\b', text, re.I):
        return []
    if re.search(r'^\s*(?:(?:which|what)\s+(?:(?:audio|subtitle)\s+)?languages?\b|'
                 r'(?:hvilke|hvilket)\s+(?:lyd|undertekst)?sprog\b|'
                 r'(?:does|is)\b.+\b(?:have|available)\b|har\b.+\bundertekster\b)', text, re.I):
        return []
    languages, evidence = set(), []
    previous_end, previous_positive = 0, False
    for match in _LANGUAGE_FEATURE.finditer(text):
        prefix = re.split(r'[.!?;]', text[:match.start()])[-1]
        # "no longer than" is a duration bound, not a negated subtitle request.
        polarity = re.sub(r'\b(?:no|not) (?:more|longer) than\b|\bikke (?:mere|længere) end\b', '', prefix, flags=re.I)
        negative = re.search(r"\b(?:not|without|no|never|don't|avoid|uden|ikke|ingen|hverken)\b", polarity, re.I)
        intro = re.search(r'\b(?:with|med|that have|which have|som har|der har)\s*$', prefix, re.I)
        linked = previous_positive and re.fullmatch(r'\s*(?:and|og|,|&)\s*', text[previous_end:match.start()], re.I)
        positive = not negative and bool(intro or linked)
        previous_end, previous_positive = match.end(), positive
        kind = match['kind_before'] or match['kind_after']
        if not positive or kind.casefold() in {'audio', 'lyd'}:
            continue
        tail = text[match.end():]
        if re.match(r'\s*,?\s*(?:or\b|eller\b|/|(?:and|og)\s+' + _LANGUAGE_NAME + r'\b(?!\s+(?:audio|lyd)\b))', tail, re.I):
            return []
        if re.match(r'\s*(?:(?:that|which|som|der)\s+)?(?:(?:are|is|er)\s+)?(?:not|ikke)\s+(?:required|needed|necessary|nødvendige?)\b', tail, re.I):
            return []
        name = match['before'] or match['after']
        languages.update(code for code, pattern in _SUBTITLE_LANGUAGES.items() if re.fullmatch(pattern, name, re.I))
        evidence.append(match.group())
    if len(languages) != 1:
        return []
    wanted = languages.pop()
    filters = decision['filters']
    if filters.get('subtitle_language') == wanted:
        return []
    before = filters.get('subtitle_language')
    filters['subtitle_language'] = wanted
    return [{'field': 'subtitle_language', 'before': before, 'after': wanted,
             'reason': 'explicit_subtitle_requirement', 'evidence': evidence}]


_DURATION_MAX = re.compile(
    r'\b(?:at most|no (?:more|longer) than|up to|maximum(?: of)?|max\.?|'
    r'højst|maks(?:imalt)?\.?|ikke (?:mere|længere) end)\s+'
    r'(?P<amount>\d+(?:[.,]\d+)?|one|an?|en|én|et|ét|half an?|en halv)\s+'
    r'(?P<unit>minutes?|mins?|minutter|minut|hours?|hrs?|timer?)\b', re.I)


def apply_duration_requirement(decision, question):
    """Ground a simple inclusive duration bound; preserve explicitly requested live scope.

    Compound amounts, alternatives, strict bounds and optional wishes are left to
    the existing router. This does not infer a duration from dates or clock times.
    """
    if decision['tool'] != SEARCH_DB:
        return []
    text = re.sub(r'"[^"\n]*"|“[^”\n]*”|(?<!\w)\x27[^\x27\n]*\x27(?!\w)', ' ', question)
    title = decision['filters'].get('title')
    if title:
        text = re.sub(re.escape(str(title)), ' ', text, flags=re.I)
    if re.search(r'\b(?:preferably|ideally|if possible|helst|om muligt|hvis muligt|optional)\b', text, re.I):
        return []
    if re.search(r'^\s*(?:does\b|is\b|how long\b|hvor (?:lang|længe)\b|varer\b)', text, re.I):
        return []
    candidates = list(_DURATION_MAX.finditer(text))
    if len(candidates) != 1:
        return []
    match = candidates[0]
    if re.search(r"\b(?:not|don't|avoid|ikke|uden)\b", text[:match.start()], re.I):
        return []
    if re.match(r'\s*(?:or\b|eller\b|[-/]|(?:(?:and|og)\s+)?(?:\d|one\b|two\b|en\b|én\b|to\b|half\b))', text[match.end():], re.I):
        return []
    if re.match(r'\s*(?:(?:and|og)\s+)?\w+\s+(?:minutes?|mins?|minutter|minut|hours?|timer?)\b', text[match.end():], re.I):
        return []
    amount = match['amount'].casefold()
    words = {'one': 1, 'a': 1, 'an': 1, 'en': 1, 'én': 1, 'et': 1, 'ét': 1,
             'half a': .5, 'half an': .5, 'en halv': .5}
    number = words[amount] if amount in words else float(amount.replace(',', '.'))
    minutes = number * (60 if re.fullmatch(r'hours?|hrs?|timer?', match['unit'], re.I) else 1)
    if not math.isfinite(minutes) or float(minutes) != int(minutes):
        return []
    if not 1 <= minutes <= 600:
        return []
    wanted, filters, changes = str(int(minutes)), decision['filters'], []
    if str(filters.get('max_duration_minutes')) != wanted:
        changes.append({'field': 'max_duration_minutes', 'before': filters.get('max_duration_minutes'),
                        'after': wanted, 'reason': 'explicit_max_duration', 'evidence': match.group()})
        filters['max_duration_minutes'] = wanted
    # apply_scope may retain a model-proposed "now" solely because source is set.
    # An explicit duration alone supplies no evidence for a programme-guide request.
    from data.psm.live import channel_in_question
    scheduled = (_guide_intent(text) or GUIDE_PERIOD.search(text) or GUIDE_CLOCK.search(text)
                 or GUIDE_DATE.search(text) or channel_in_question(text))
    if not scheduled and filters.get('live') is not None:
        changes.append({'field': 'live', 'before': filters.pop('live'), 'after': None,
                        'reason': 'duration_is_not_schedule', 'evidence': match.group()})
    return changes
