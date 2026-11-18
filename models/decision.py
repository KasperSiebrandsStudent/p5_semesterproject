"""Routing layer: FunctionGemma picks a tool and fills a structured search.

search_db output is a dict:
    {"tool": "search_db", "query": "documentary", "filters": {"genres": "documentary", "rating": "7"}}

query   -> free text, ranked by BM25
filters -> typed metadata filters, using the field modes in movie_query_template.xml

Tool schemas and names live in models/tool.py. FunctionGemma runs on the
Ollama server on the MLOps cluster, the same server as the LLM (models/llm.py).

The router model is selected with DECISION_MODEL in .env.
"""

import os
import re
from xml.etree import ElementTree as ET

from dotenv import load_dotenv
from models.llm import KEEP_ALIVE, client
from models.query_builder import NUMBER, load_template, parse_limit
from models.tool import FINETUNED_PROMPT, LLM_ANSWER, LLM_TOOL, SEARCH_DB, SEARCH_TOOL, TOOL_NAMES, TOOLS
from retrieval.fusion import search_mode
from config import load_yaml

load_dotenv()
DECISION_CONFIG = load_yaml("decision.yaml")
PSM_SOURCES = load_yaml("psm.yaml")["sources"]

# FunctionGemma on the Ollama server. model is the one trained in finetune/;
# until finetune/sync.py has put it on the server, the chat uses fallback_model,
# the untrained base (downloaded there if missing).
FUNCTIONGEMMA_MODEL = DECISION_CONFIG["model"]
FALLBACK_MODEL = DECISION_CONFIG.get("fallback_model", "functiongemma:latest")
# models trained in finetune/ get the short prompt they were trained with;
# any other model gets ROUTER_SYSTEM_PROMPT with its rules and examples
FINETUNED_MODELS = set(DECISION_CONFIG.get("finetuned_models", [FUNCTIONGEMMA_MODEL]))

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
    r"\b(?:with|starring|featuring|played by)\s+"
    r"(.+?)(?=\s+\b(?:from|before|after|in|released|made|rated|rating|"
    r"about)\b|[.!?;]|$)",
    re.IGNORECASE,
)


def _extract_casts(text):
    """Extract multi-word actor names introduced by a cast-related phrase."""
    match = CAST_RE.search(text or "")
    if not match:
        return []
    candidates = re.split(r"\s+(?:and|&)\s+|,\s*", match.group(1), flags=re.I)
    values = []
    for candidate in candidates:
        value = re.sub(r"\s+", " ", candidate).strip()
        if len(re.findall(r"[^\W\d_]+", value)) >= 2:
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
    decision["query"] = _clean(rest)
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


def _apply_source(decision, query):
    """Convert an explicit configured broadcaster mention into an index constraint."""
    if decision["tool"] != SEARCH_DB:
        return decision

    mentioned = set()
    for source_name, config in PSM_SOURCES.items():
        aliases = [source_name, *config.get("query_aliases", [])]
        if any(re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", query or "", re.I) for alias in aliases):
            mentioned.add(source_name)
    if len(mentioned) == 1:
        decision["filters"]["source"] = mentioned.pop()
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

    def __init__(self, template=None, model=FUNCTIONGEMMA_MODEL, num_predict=96, think=None, fallback=True):
        self.template = template if template is not None else load_template()
        self.model = model
        self.num_predict = num_predict
        self.think = think

        installed_models = [model["model"] for model in client.list()["models"]]
        if self.model in FINETUNED_MODELS and self.model not in installed_models:
            # a trained model cannot be downloaded; it comes from finetune/sync.py
            if not fallback:
                raise RuntimeError(f"'{self.model}' is not on the Ollama server; run python -m finetune.sync")
            print(f"Trained router '{self.model}' is not on the server yet (python -m finetune.sync); "
                  f"using the untrained '{FALLBACK_MODEL}'.")
            self.model = FALLBACK_MODEL
        if self.model not in installed_models:
            print(f"Model '{self.model}' not found. Downloading...")
            client.pull(self.model)
            print(f"Decision model '{self.model}' downloaded.")
        else:
            print(f"Decision model '{self.model}' is available.")

        self.finetuned = self.model in FINETUNED_MODELS
        self.system_prompt = FINETUNED_PROMPT if self.finetuned else ROUTER_SYSTEM_PROMPT
        print(f"Router prompt: {'the fine-tuned prompt' if self.finetuned else 'ROUTER_SYSTEM_PROMPT'}")

    # ------------------------------------------------------------------
    # FunctionGemma inference
    # ------------------------------------------------------------------

    def _generate(self, query):
        messages = [
            # "developer" is FunctionGemma's own role, as in finetune/ (Ollama renders "system" the same)
            {"role": "developer" if self.finetuned else "system", "content": self.system_prompt},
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
        decision = _apply_source(decision, query)

        # The mode decides which retriever counts most in the fusion
        # (mode_weights in config/fusion.yaml).
        if decision["tool"] == SEARCH_DB:
            decision["mode"] = search_mode(decision.get("query"), decision.get("filters"))

        if trace is not None:
            trace.add(
                router_raw=raw,
                parsed=parsed_ok,
                overridden=overridden,
                route=decision["tool"],
                route_query=decision.get("query"),
                route_filters=decision.get("filters"),
                mode=decision.get("mode"),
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
        search_parts = []

        def add_search_part(value):
            value = (value or "").strip()
            if not value:
                return
            normalized = value.casefold()
            if all(existing.casefold() != normalized for existing in search_parts):
                search_parts.append(value)

        add_search_part(keywords)
        pairs = []

        for key, value in (filters or {}).items():
            spec = self.template.get(key)
            if spec is None:
                continue
            if spec.get("mode") == "search":
                add_search_part(value)
            else:
                pairs.append((spec, value))

        if search_parts:
            search_spec = ET.Element("keywords", {"mode": "search"})
            pairs.insert(0, (search_spec, " ".join(search_parts)))

        return pairs

    def decide(self, data):
        """Filter or transform BM25 hits before fusion. Pass-through by default."""
        return data


def load_decision_model():
    """Return the configured FunctionGemma router."""
    name = os.getenv("DECISION_MODEL", DECISION_CONFIG["provider"]).lower()
    if name != "functiongemma":
        raise ValueError("DECISION_MODEL must be 'functiongemma'")
    print(f"Decision model: {name}")
    return DecisionModel()


__all__ = ["DecisionModel", "load_decision_model"]
