"""
Routing layer: FunctionGemma picks a tool and fills a structured search.

search_db output is a dict:
    {"tool": "search_db", "query": "documentary", "filters": {"genres": "documentary", "rating": "7"}}

query   -> free text, ranked by BM25
filters -> typed metadata filters, using the field modes in movie_query_template.xml

Tool schemas and names live in models/tool.py. FunctionGemma runs on the
Ollama server on the MLOps cluster, the same server as the LLM (models/llm.py).

JevDecisionModel does the same routing with Jev (TypeSafe AI). Jev can only
choose between the tools, so the search text is the cleaned user query and
there are no filters. It needs TYPESAFE_API_KEY in .env (copy .env.example).
Which router is used is set with DECISION_MODEL in .env (functiongemma or jev),
and load_decision_model() returns that one.
"""

import os
import re
from xml.etree import ElementTree as ET

from dotenv import load_dotenv
from typesafe_sdk import Choice, TypeSafeClient

from models.llm import KEEP_ALIVE, client
from models.query_builder import NUMBER, load_template, parse_limit
from data.catalogs import catalog_format
from models.tool import LLM_ANSWER, LLM_TOOL, SEARCH_DB, SEARCH_TOOL, TOOL_NAMES, TOOLS

load_dotenv()

# FunctionGemma on the Ollama server (downloaded there if missing)
FUNCTIONGEMMA_MODEL = "functiongemma:latest"

ROUTER_SYSTEM_PROMPT = (
    "You are a router for a movie assistant. Pick exactly one tool for the user's message.\n"
    f"- Use {SEARCH_DB} when the user wants movie recommendations, wants to find a movie, "
    "or asks about movies by genre, plot, actor, director, or year.\n"
    f"- Use {LLM_ANSWER} for everything else: greetings, questions about you, small talk, "
    "and general questions that do not need the movie database.\n"
    "For search_db, put the main topic in query. Add filters only when the user states them: "
    "genres, director, cast, releaseDate (earliest year), rating (minimum score).\n"
    "Examples:\n"
    "- 'I want to watch a movie about boats' -> search_db with query 'boats'\n"
    "- 'a thriller with Tom Cruise from after 2010' -> search_db with query 'thriller', "
    "cast 'Tom Cruise', releaseDate '2010'\n"
    "- 'who are you?' -> llm_answer\n"
    "- 'hi' -> llm_answer\n"
)

if catalog_format() == "psm-jsonl":
    ROUTER_SYSTEM_PROMPT = (
        "You route requests for on-demand programmes from 3Cat and ARD. "
        "Use search_db for programme requests in Danish or English, and llm_answer for greetings. "
        "Keep exact titles unchanged. For topics include both Catalan and German search terms in query. "
        "Extract explicit constraints into source, max_duration_minutes, audio_language, "
        "subtitle_language, category or max_age_rating. Use language codes, convert hours to minutes. "
        "Do not infer viewer age, audio language from query language, genres from categories, or current playback. "
        "For filters-only requests use an empty query. Return exactly one tool call.\n"
        "Examples:\n"
        "- 'find a documentary about sunsets under an hour' -> search_db with query "
        "'documentary sunsets posta de sol Sonnenuntergang', max_duration_minutes '60'\n"
        "- 'vis programmer fra ARD med tysk tale' -> search_db with query '', source 'ard', audio_language 'de'\n"
        "- 'a series for a 10-year-old with English subtitles' -> search_db with query 'series', "
        "max_age_rating '10', subtitle_language 'en'\n"
        "- 'find Gottesgarten' -> search_db with query 'Gottesgarten'\n"
        "- 'hej' -> llm_answer\n"
        "- 'what can you help me with?' -> llm_answer\n"
    )

# Matches: call:search_db{query:<escape>...<escape>, genres:<escape>...<escape>}
CALL_RE = re.compile(r"call:(\w+)\s*\{(.*?)\}", re.DOTALL)
# Matches one key:value pair, with the value as <escape>, quoted, or bare.
ARG_RE = re.compile(
    r'(\w+)\s*:\s*(?:<escape>(.*?)<escape>|"([^"]*)"|([^,}]+))',
    re.DOTALL,
)

# Clear movie-request words. If one appears and the model did not pick
# search_db, the router searches anyway.
MOVIE_HINTS = re.compile(
    r"\b(movies?|films?|watch|recommend\w*|actors?|actress|directors?|"
    r"thrillers?|comed(?:y|ies)|horror|documentar(?:y|ies)|series)\b",
    re.IGNORECASE,
)
if catalog_format() == "psm-jsonl":
    MOVIE_HINTS = re.compile(
        r"\b(program\w*|udsend\w*|dokumentar\w*|se|find|vis|3cat|ard|watch|show|documentar\w*|film\w*|series)\b",
        re.IGNORECASE,
    )

STOPWORDS = {
    "i", "want", "to", "watch", "a", "an", "the", "about", "movie", "movies",
    "film", "films", "show", "me", "some", "please", "find", "good", "any",
    "would", "could", "like", "give", "recommend", "something", "have",
    "for", "in", "of", "with", "that", "is", "it", "can", "you",
}


# A rating limit in the user's text, e.g. "rating above 3", "rated at least 3.5",
# "a score over 2.5", "rating 4 or more". parse_limit() reads the operator.
RATING_RE = re.compile(
    rf"\b(?:rating|rated|score|scored)\b[^\d]{{0,25}}?{NUMBER}"
    r"(?:\s*(?:or more|or higher|or less|or lower|\+))?",
    re.IGNORECASE,
)


def _clean(text):
    if catalog_format() == "psm-jsonl":
        return str(text).strip()
    """Lowercase, keep word tokens, drop filler words."""
    words = re.findall(r"\w+", (text or "").lower())
    return " ".join(w for w in words if w not in STOPWORDS)


def _extract_rating(text):
    """Find a rating limit in the text.

    Returns the limit as a filter value (e.g. ">3") and the text without it,
    or (None, text) if there is no rating limit.
    """
    match = RATING_RE.search(text or "")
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

    if catalog_format() == "psm-jsonl":
        return decision
    rating, _ = _extract_rating(query)
    if rating is None:
        return decision

    _, rest = _extract_rating(decision["query"])
    decision["query"] = _clean(rest)
    decision["filters"]["rating"] = rating
    return decision


# Explicit constraints in a PSM request. The router model does not always fill
# them, and sometimes fills one the user never asked for, so they are checked
# against the user's own text.
LANGUAGES = {
    "danish": "da", "dansk": "da", "danske": "da",
    "english": "en", "engelsk": "en", "engelske": "en",
    "german": "de", "tysk": "de", "tyske": "de",
    "catalan": "ca", "catalansk": "ca", "catalanske": "ca",
    "spanish": "es", "spansk": "es", "spanske": "es",
}
LANGUAGES.update({code: code for code in tuple(LANGUAGES.values())})
LANGUAGE = "(" + "|".join(LANGUAGES) + ")"

DURATION_RE = re.compile(
    r"\b(?:under|less than|shorter than|no longer than|max(?:imum)?|at most|up to|højst|mindre end|kortere end|op til)\s+"
    r"(?:varer\s+)?(?:an?\s+|en\s+|et\s+)?(half\s+an?\s+|halv\s+)?(\d+(?:[.,]\d+)?)?\s*"
    r"(hours?|hrs?|timer|time|minutes?|minutter|mins?)\b",
    re.IGNORECASE,
)
AUDIO_RE = re.compile(
    rf"\b{LANGUAGE}\s+(?:audio|speech|tale|lyd)\b|\b(?:audio|speech|tale|lyd|spoken)\s+(?:in|på)\s+{LANGUAGE}\b",
    re.IGNORECASE,
)
SUBTITLE_RE = re.compile(
    rf"\b{LANGUAGE}\s+(?:subtitles|undertekster)\b|\b(?:subtitles|subtitled|undertekster|tekstet)\s+(?:in|på)\s+{LANGUAGE}\b",
    re.IGNORECASE,
)
AGE_RE = re.compile(
    r"\b(?:for|til|på)\s+(?:an?\s+|en\s+|et\s+|børn\s+på\s+|kids\s+aged\s+)?(\d{1,2})[- ]?"
    r"(?:year[- ]olds?|years?\s+old|årig\w*|år)\b",
    re.IGNORECASE,
)
AGE_RATING_RE = re.compile(
    r"\b(?:age\s+rating|aldersgrænse|aldersmærkning)\D{0,30}?(\d{1,2})\b",
    re.IGNORECASE,
)
SOURCE_RE = re.compile(r"\b(3cat|ard)\b", re.IGNORECASE)
LIVE_RE = re.compile(r"\b(?:live\w*)\b", re.IGNORECASE)
CHANNEL_RE = re.compile(r"\b(?:channels?|kanal\w*)\b", re.IGNORECASE)
EVENT_RE = re.compile(r"\b(?:events?|begivenhed\w*)\b", re.IGNORECASE)
CATEGORY_RE = re.compile(r"\b(?:categor\w*|kategori\w*)\b", re.IGNORECASE)


def _language(match):
    """The language code from the first language word in a match."""
    word = next(group for group in match.groups() if group)
    return LANGUAGES[word.lower()]


def _psm_constraints(text):
    """Find the explicit constraints in a PSM request.

    Returns the filters as the strings the router would give, and the
    matches so they can be removed from the search text.
    """
    found = {}
    spans = []

    match = DURATION_RE.search(text)
    if match:
        half, number, unit = match.groups()
        minutes = float(number.replace(",", ".")) if number else 1.0
        if half:
            minutes = 0.5
        if unit.lower().startswith(("h", "t")):
            minutes *= 60
        found["max_duration_minutes"] = f"{minutes:g}"
        spans.append(match.group(0))

    match = AUDIO_RE.search(text)
    if match:
        found["audio_language"] = _language(match)
        spans.append(match.group(0))

    match = SUBTITLE_RE.search(text)
    if match:
        found["subtitle_language"] = _language(match)
        spans.append(match.group(0))

    match = AGE_RE.search(text) or AGE_RATING_RE.search(text)
    if match:
        found["max_age_rating"] = match.group(1)
        spans.append(match.group(0))

    match = SOURCE_RE.search(text)
    if match:
        found["source"] = match.group(1).lower()
        spans.append(match.group(0))

    # live channels and events are only searched when the request says live
    match = LIVE_RE.search(text)
    if match:
        found["content_scope"] = "live"
        spans.append(match.group(0))
        if CHANNEL_RE.search(text) and not EVENT_RE.search(text):
            found["live_kind"] = "channel"
        elif EVENT_RE.search(text) and not CHANNEL_RE.search(text):
            found["live_kind"] = "event"

    return found, spans


def _apply_psm_rules(decision, query):
    """Check the router's filters against the user's request (PSM catalogue).

    A filter is only kept when the request states it. A constraint the model
    missed is read from the request, and its words are taken out of the
    search text. A category is only a filter when the request asks for a
    category by name ("in the category Dokus"), otherwise it goes back into
    the search text if the request has the word, since the categories of the
    broadcasters are not mapped to genres. A category the model made up
    ("Catalan" for a 3Cat request) is dropped. Live is only searched when the
    request says live (docs/contracts/live_search_v1.json).
    """
    if decision["tool"] != SEARCH_DB:
        return decision

    found, _ = _psm_constraints(query)
    filters = {}
    search_text = decision["query"]

    category = decision["filters"].get("category")
    if category:
        named = CATEGORY_RE.search(query) and category.casefold() in query.casefold()
        if named:
            filters["category"] = category
        elif category.casefold() in query.casefold():
            search_text = f"{search_text} {category}".strip()

    filters.update(found)

    _, spans = _psm_constraints(search_text)
    for span in spans:
        search_text = search_text.replace(span, " ")
    # a number the request does not have on its own, like "3" from "3Cat"
    request_words = set(re.findall(r"\w+", query.casefold()))
    words = [w for w in search_text.split() if not w.isdigit() or w in request_words]
    search_text = " ".join(words)
    # Only clear grammatical scaffolding when the original request has no
    # substantive topic either. A quoted title must always remain searchable.
    remainder = query
    for span in _psm_constraints(query)[1]:
        remainder = remainder.replace(span, " ")
    scaffolding = {"find", "show", "me", "please", "the", "a", "an", "some",
                   "programme", "programmes", "program", "programs", "from", "with",
                   "vis", "mig", "venligst", "programmer", "fra", "med", "noget"}
    tokens = re.findall(r"\w+", remainder.casefold())
    if found and not any(char in query for char in ('"', '“', '”')) and tokens and all(
            word in scaffolding for word in tokens):
        search_text = ""
    decision["query"] = search_text
    decision["filters"] = filters
    return decision


class DecisionModel:
    """Routes user queries with FunctionGemma and builds structured searches.

    model can be any Ollama model with tool calling. The benchmark passes the
    LLM (gpt-oss) here, so both pipelines use exactly the same structure and
    only the model that picks the tool is different.

    num_predict caps the output, like max_new_tokens=96 in the first version.
    Without it FunctionGemma can keep generating after the call and the server
    stays busy. think is only for thinking models (gpt-oss: "low").
    """

    def __init__(self, template=None, model=FUNCTIONGEMMA_MODEL, num_predict=96, think=None):
        self.template = template if template is not None else load_template()
        self.model = model
        self.num_predict = num_predict
        self.think = think

        installed_models = [model["model"] for model in client.list()["models"]]
        if self.model not in installed_models:
            print(f"Model '{self.model}' not found. Downloading...")
            client.pull(self.model)

    # ------------------------------------------------------------------
    # FunctionGemma inference
    # ------------------------------------------------------------------

    def _generate(self, query):
        messages = [
            {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
            {"role": "user", "content": query},
        ]
        response = client.chat(
            model=self.model,
            messages=messages,
            tools=TOOLS,
            think=self.think,
            keep_alive=KEEP_ALIVE,
            options={"temperature": 0, "num_predict": self.num_predict},
        )

        calls = response.message.tool_calls or []
        if not calls:
            return response.message.content or ""

        # Ollama has already parsed the call, so it is written back in
        # FunctionGemma's own format and goes through the same _parse()
        call = calls[0].function
        args = ", ".join(f"{key}:<escape>{value}<escape>" for key, value in (call.arguments or {}).items())
        return f"call:{call.name}{{{args}}}"

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_args(args_text):
        """Turn 'query:<escape>boats<escape>, rating:7' into {'query': 'boats', 'rating': '7'}."""
        args = {}
        for match in ARG_RE.finditer(args_text):
            key = match.group(1)
            value = next((g for g in match.groups()[1:] if g is not None), "").strip()
            if value:
                args[key] = value
        return args

    @classmethod
    def _parse(cls, text):
        """Turn raw FunctionGemma output into a route dict, or None."""
        match = CALL_RE.search(text)
        if not match:
            return None

        name, args_text = match.group(1), match.group(2)
        if name not in TOOL_NAMES:
            return None

        args = cls._parse_args(args_text)

        # The model sometimes picks llm_answer but still passes search
        # arguments (query, cast, director...). Treat that as a search.
        if name == LLM_ANSWER and args:
            name = SEARCH_DB

        if name == LLM_ANSWER:
            return {"tool": LLM_ANSWER}

        query = _clean(args.pop("query", ""))
        filters = args

        if not query and not filters:
            return None

        return {"tool": SEARCH_DB, "query": query, "filters": filters}
    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def route(self, query, trace=None):
        """Decide which tool handles the query and build the structured search.

        Returns:
          {"tool": "llm_answer"}
          {"tool": "search_db", "query": "<keywords>", "filters": {...}}

        Order of decisions:
          1. The model's parsed call, if the output could be parsed.
          2. If the output could not be parsed, llm_answer.
          3. If the query contains a clear movie word and the model did not
             choose search_db, search with the cleaned query and no filters.
          4. A rating limit in the user's text ("rating above 3") always
             becomes the rating filter, not search words.
        """
        # Open the step before the model runs, so its time is measured.
        if trace is not None:
            trace.step("Route query")

        raw = self._generate(query)
        decision = self._parse(raw)
        parsed_ok = decision is not None

        if decision is None:
            decision = {"tool": LLM_ANSWER}

        overridden = False
        if MOVIE_HINTS.search(query) and decision["tool"] != SEARCH_DB:
            decision = {
                "tool": SEARCH_DB,
                "query": _clean(query) or query.strip(),
                "filters": {},
            }
            overridden = True

        if decision["tool"] == SEARCH_DB and not decision["query"] and not decision["filters"]:
            decision["query"] = _clean(query) or query.strip()

        decision = _apply_rating(decision, query)
        if catalog_format() == "psm-jsonl":
            decision = _apply_psm_rules(decision, query)

        if trace is not None:
            trace.add(
                router_raw=raw,
                parsed=parsed_ok,
                overridden=overridden,
                route=decision["tool"],
                route_query=decision.get("query"),
                route_filters=decision.get("filters"),
            )

        return decision

    def build_filled(self, keywords, filters=None):
        """Build the (spec, value) pairs that BM25Search.search expects.

        keywords -> joined with any search-mode filter values into one BM25 query
        filters  -> each key is looked up in the template:
                    mode "search" joins the BM25 text,
                    any other mode becomes a typed filter (contains, year_min, min, ...)
        Unknown keys are ignored.
        """
        search_parts = [keywords] if keywords else []
        pairs = []

        for key, value in (filters or {}).items():
            if key == "keywords":
                search_parts.append(value)
                continue
            spec = self.template.get(key)
            if spec is None:
                continue
            if spec.get("mode") == "search":
                search_parts.append(value)
            else:
                pairs.append((spec, value))

        if search_parts:
            # the PSM search contract calls the search text "query"
            search_tag = "query" if catalog_format() == "psm-jsonl" else "keywords"
            search_spec = ET.Element(search_tag, {"mode": "search"})
            pairs.insert(0, (search_spec, " ".join(search_parts)))

        return pairs

    def decide(self, data):
        """Filter or transform BM25 hits before fusion. Pass-through by default."""
        return data


class JevDecisionModel(DecisionModel):
    """Routes user queries with Jev. Uses the same search builder and hook."""

    def __init__(self, template=None):
        # FunctionGemma is not loaded, only the template is needed
        self.template = template if template is not None else load_template()
        # reads TYPESAFE_API_KEY and TYPESAFE_DEFAULT_MODEL from the environment
        self.jev = TypeSafeClient()

    def route(self, query, trace=None):
        """Ask Jev which tool handles the query.

        Returns the same dicts as DecisionModel.route(). Jev gives no
        arguments, so a search uses the cleaned query and no filters.
        """
        if trace is not None:
            trace.step("Route query")

        response = self.jev.system_one(
            state={"query": query},
            questions={
                "tool": Choice(
                    instructions="Which tool should handle the user's message?",
                    criteria={
                        SEARCH_DB: SEARCH_TOOL["function"]["description"],
                        LLM_ANSWER: LLM_TOOL["function"]["description"],
                    },
                ),
            },
        )
        answer = response.answers["tool"]

        if answer.choice == SEARCH_DB:
            decision = {"tool": SEARCH_DB, "query": _clean(query) or query.strip(), "filters": {}}
        else:
            decision = {"tool": LLM_ANSWER}

        decision = _apply_rating(decision, query)

        if trace is not None:
            trace.add(
                router_raw=answer.choice,
                confidence=answer.confidence,
                probabilities=answer.probabilities,
                route=decision["tool"],
                route_query=decision.get("query"),
                route_filters=decision.get("filters"),
            )

        return decision


DECISION_MODELS = {
    "functiongemma": DecisionModel,
    "jev": JevDecisionModel,
}


def load_decision_model():
    """Return the router named by DECISION_MODEL in .env (functiongemma by default)."""
    name = os.getenv("DECISION_MODEL", "functiongemma").lower()
    if catalog_format() == "psm-jsonl" and name != "functiongemma":
        raise ValueError("PSM structured filters currently require DECISION_MODEL=functiongemma")
    if name not in DECISION_MODELS:
        raise ValueError(f"DECISION_MODEL must be one of {list(DECISION_MODELS)}, not '{name}'")
    print(f"Decision model: {name}")
    return DECISION_MODELS[name]()


__all__ = ["DecisionModel", "JevDecisionModel", "load_decision_model"]
