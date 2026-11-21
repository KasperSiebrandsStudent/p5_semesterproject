"""Routing layer: FunctionGemma picks a tool and fills a structured search.

search_db output is a dict:
    {"tool": "search_db", "query": "documentary", "filters": {"genres": "documentary", "rating": "7"}}

query   -> free text, ranked by BM25
filters -> typed metadata filters, using the field modes in movie_query_template.xml

Tool schemas and names live in models/tool.py. FunctionGemma runs on the
Ollama server on the MLOps cluster, the same server as the LLM (models/llm.py).

The router model is selected with DECISION_MODEL in .env.
"""

from copy import deepcopy
import os
import re
from xml.etree import ElementTree as ET

from dotenv import load_dotenv
from eval.tracing import operation, record_usage
from models.llm import KEEP_ALIVE, client
from models.query_builder import load_template
from models.router_rules import ROUTER_SYSTEM_PROMPT, _clean, apply_rules, apply_scope, apply_subtitle_requirement, apply_duration_requirement, has_explicit_schedule
from models.tool import FINETUNED_PROMPT, LLM_ANSWER, SEARCH_DB, TOOL_NAMES, TOOLS
from retrieval.fusion import search_mode
from config import load_yaml

load_dotenv()
DECISION_CONFIG = load_yaml("decision.yaml")

# FunctionGemma on the Ollama server. model is the one trained in finetune/;
# until finetune/sync.py has put it on the server, the chat uses fallback_model,
# the untrained base (downloaded there if missing).
FUNCTIONGEMMA_MODEL = DECISION_CONFIG["model"]
FALLBACK_MODEL = DECISION_CONFIG.get("fallback_model", "functiongemma:latest")
# models trained in finetune/ get the short prompt they were trained with;
# any other model gets ROUTER_SYSTEM_PROMPT with its rules and examples
FINETUNED_MODELS = set(DECISION_CONFIG.get("finetuned_models", [FUNCTIONGEMMA_MODEL]))

# Matches: call:search_db{query:<escape>...<escape>, genres:<escape>...<escape>}
CALL_RE = re.compile(r"call:(\w+)\s*\{(.*?)\}", re.DOTALL)
WATCH_TITLE = re.compile(r"\bwatch\s+(.+?\s/\s.+?)\s*[?!.]*$", re.I)
MIXED_AVAILABILITY = re.compile(r"\b(?:live\s+or\s+on[ -]demand|on[ -]demand\s+or\s+live)\b", re.I)
PRONOUN_QUERY = re.compile(r"^(?:him|her|them|he|she|they|it|his|hers|their|theirs|its|this|that)$", re.I)
FAN_OF = re.compile(r"\bfan\s+of\s+([^,?.!;]+)", re.I)
LIVE_MATCHDAY = re.compile(r"\blive\s+on\s+j(\d+)\s*\??$", re.I)
# Matches one key:value pair, with the value as <escape>, quoted, or bare.
ARG_RE = re.compile(
    r'(\w+)\s*:\s*(?:<escape>(.*?)<escape>|"([^"]*)"|([^,}]+))',
    re.DOTALL,
)

class DecisionModel:
    """Routes user queries with FunctionGemma and builds structured searches.

    model can be any Ollama model with tool calling. The benchmark passes the
    LLM (gpt-oss) here, so both pipelines use exactly the same structure and
    only the model that picks the tool is different.

    num_predict caps the output, like max_new_tokens=96 in the first version.
    Without it FunctionGemma can keep generating after the call and the server
    stays busy. think is only for thinking models (gpt-oss: "low").
    """

    finetuned = False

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
        with operation("call", "Ollama chat", model=self.model) as event:
            response = client.chat(
                model=self.model,
                messages=messages,
                tools=TOOLS,
                think=self.think,
                keep_alive=KEEP_ALIVE,
                options={"temperature": 0, "num_predict": self.num_predict},
            )
            record_usage(event, response)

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
    def _parse(cls, text, *, finetuned=False):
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
        if name == LLM_ANSWER and args and not finetuned:
            name = SEARCH_DB

        if name == LLM_ANSWER:
            return {"tool": LLM_ANSWER}

        query = args.pop("query", "")
        if not finetuned:
            query = _clean(query)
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

        Both routers validate source, channel and schedule against the question.
        The baseline also applies the catalogue rules for titles, ratings and actors.
        """
        # Open the step before the model runs, so its time is measured.
        if trace is not None:
            trace.step("Route query")

        raw = self._generate(query)
        decision = self._parse(raw, finetuned=self.finetuned)
        parsed_ok = decision is not None
        if trace is not None:
            trace.add(router_raw=raw, router_parsed=deepcopy(decision))

        overridden = False
        if not self.finetuned:
            decision, parsed_ok, overridden = apply_rules(decision, query)
        elif decision is None:
            decision = {"tool": LLM_ANSWER}

        watch = WATCH_TITLE.search(query)
        matchday = LIVE_MATCHDAY.search(query)
        if watch:
            title = watch.group(1).strip()
            decision = {"tool": SEARCH_DB, "query": "", "filters": {"title": title}, "programme_title": title}
        elif matchday:
            from data.psm.live import resolve_channels

            round_number = matchday.group(1)
            if not resolve_channels(f"J{round_number}"):
                decision = {
                    "tool": LLM_ANSWER,
                    "answer": f"J{round_number} means matchday {int(round_number)} in that sports title. "
                              "Which channel or match would you like to look up?",
                }
        elif MIXED_AVAILABILITY.search(query) and decision["tool"] == SEARCH_DB:
            decision["filters"].pop("live", None)
            decision["include_live"] = True

        if (
            decision["tool"] == LLM_ANSWER and "answer" not in decision
            and has_explicit_schedule(query)
        ):
            decision = {"tool": SEARCH_DB, "query": query.strip(), "filters": {}}
            overridden = True

        subtitle_corrections = []
        duration_corrections = []
        # The mode decides which retriever counts most in the fusion
        # (mode_weights in config/fusion.yaml).
        if decision["tool"] == SEARCH_DB:
            filters = decision["filters"]
            for key in filters.keys() - self.template.keys():
                del filters[key]
            apply_scope(decision, query, use_guide=not decision.get("include_live") and not watch)
            subtitle_corrections = apply_subtitle_requirement(decision, query)
            if subtitle_corrections:
                overridden = True
            duration_corrections = apply_duration_requirement(decision, query)
            if duration_corrections:
                overridden = True
            # A pronoun alone drops the subject needed for retrieval. Recover a
            # stated "fan of" subject, or retain the standalone question so the
            # search has its context instead of guessing an entity.
            if PRONOUN_QUERY.fullmatch(str(decision.get("query") or "").strip()):
                subject = FAN_OF.search(query)
                recovered = subject.group(1).strip() if subject else query.strip()
                if recovered:
                    decision["query"] = recovered
                    overridden = True
            decision["mode"] = search_mode(decision.get("query"), filters)

        if trace is not None:
            trace.add(
                router_raw=raw,
                parsed=parsed_ok,
                overridden=overridden,
                subtitle_corrections=subtitle_corrections,
                duration_corrections=duration_corrections,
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
