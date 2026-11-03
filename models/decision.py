"""
Routing layer: FunctionGemma picks a tool and fills a structured search.

search_db output is a dict:
    {"tool": "search_db", "query": "documentary", "filters": {"genres": "documentary", "rating": "7"}}

query   -> free text, ranked by BM25
filters -> typed metadata filters, using the field modes in movie_query_template.xml

Tool schemas and names live in models/tool.py. Runs on CPU.
"""

import os
import re
from xml.etree import ElementTree as ET

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

from models.query_builder import load_template
from models.tool import LLM_ANSWER, SEARCH_DB, TOOL_NAMES, TOOLS

# Set this to your local FunctionGemma directory, or export FUNCTIONGEMMA_PATH.
FUNCTIONGEMMA_PATH = os.environ.get(
    "FUNCTIONGEMMA_PATH",
    "/Users/kaspe/Desktop/AAU/P5/models/functiongemma",
)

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

STOPWORDS = {
    "i", "want", "to", "watch", "a", "an", "the", "about", "movie", "movies",
    "film", "films", "show", "me", "some", "please", "find", "good", "any",
    "would", "could", "like", "give", "recommend", "something", "have",
    "for", "in", "of", "with", "that", "is", "it", "can", "you",
}


def _clean(text):
    """Lowercase, keep word tokens, drop filler words."""
    words = re.findall(r"\w+", (text or "").lower())
    return " ".join(w for w in words if w not in STOPWORDS)


class DecisionModel:
    """Routes user queries with FunctionGemma and builds structured searches."""

    def __init__(self, model_path=FUNCTIONGEMMA_PATH, template=None):
        self.template = template if template is not None else load_template()
        self.device = torch.device("cpu")
        self.tokenizer = AutoTokenizer.from_pretrained(model_path)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_path,
            dtype=torch.float32,
        ).to(self.device)
        self.model.eval()

    # ------------------------------------------------------------------
    # FunctionGemma inference
    # ------------------------------------------------------------------

    def _generate(self, query):
        messages = [
            {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
            {"role": "user", "content": query},
        ]
        inputs = self.tokenizer.apply_chat_template(
            messages,
            tools=TOOLS,
            add_generation_prompt=True,
            return_dict=True,
            return_tensors="pt",
        ).to(self.device)

        with torch.no_grad():
            output_ids = self.model.generate(
                **inputs,
                max_new_tokens=96,
                do_sample=False,
            )

        new_tokens = output_ids[0][inputs["input_ids"].shape[-1]:]
        return self.tokenizer.decode(new_tokens, skip_special_tokens=False)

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
            search_spec = ET.Element("keywords", {"mode": "search"})
            pairs.insert(0, (search_spec, " ".join(search_parts)))

        return pairs

    def decide(self, data):
        """Filter or transform BM25 hits before fusion. Pass-through by default."""
        return data


__all__ = ["DecisionModel"]