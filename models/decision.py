"""Routing layer: FunctionGemma picks a tool and fills a structured search.

search_db output is a dict:
    {"tool": "search_db", "query": "documentary", "filters": {"genres": "documentary", "rating": "7"}}

query   -> free text, ranked by BM25
filters -> typed metadata filters, using the field modes in movie_query_template.xml

Tool schemas and names live in models/tool.py. The fine-tuned FunctionGemma uses
the CUDA Transformers service; the base and general LLM remain on Ollama.

The router model is selected with DECISION_MODEL in .env.
"""

import os
import re
import requests
from xml.etree import ElementTree as ET

from dotenv import load_dotenv
from models.llm import KEEP_ALIVE, client
from models.query_builder import load_template
from models.tool import FINETUNED_PROMPT, LLM_ANSWER, SEARCH_DB, TOOL_NAMES, TOOLS
from retrieval.fusion import search_mode
from config import load_yaml

load_dotenv()
DECISION_CONFIG = load_yaml("decision.yaml")

# The fine-tuned FunctionGemma checkpoint is loaded by finetune/serve.py;
# until finetune/sync.py loads it, the chat uses fallback_model on Ollama.
FUNCTIONGEMMA_MODEL = DECISION_CONFIG["model"]
FALLBACK_MODEL = DECISION_CONFIG.get("fallback_model", "functiongemma:latest")
FINETUNED_MODELS = set(DECISION_CONFIG.get("finetuned_models", [FUNCTIONGEMMA_MODEL]))

# Matches: call:search_db{query:<escape>...<escape>, genres:<escape>...<escape>}
CALL_RE = re.compile(r"call:(\w+)\s*\{(.*?)\}", re.DOTALL)
# Matches one key:value pair, with the value as <escape>, quoted, or bare.
ARG_RE = re.compile(
    r'(\w+)\s*:\s*(?:<escape>(.*?)<escape>|"([^"]*)"|([^,}]+))',
    re.DOTALL,
)


class DecisionModel:
    """Routes user queries with FunctionGemma and builds structured searches.

    model can be any Ollama model with tool calling. The benchmark passes the
    general LLM here, so both pipelines use the same structure and only the
    model that picks the tool is different.

    num_predict caps the output, like max_new_tokens=96 in the first version.
    Without it FunctionGemma can keep generating after the call and the server
    stays busy. think is only for thinking models (gpt-oss: "low").
    """

    def __init__(self, template=None, model=FUNCTIONGEMMA_MODEL, num_predict=96, think=None, fallback=True):
        self.template = template if template is not None else load_template()
        self.model = model
        self.num_predict = num_predict
        self.think = think
        self.use_transformer = (
            self.model in FINETUNED_MODELS and DECISION_CONFIG.get("backend") == "transformers"
        )
        self.transformer_host = DECISION_CONFIG.get("transformer_host", "http://127.0.0.1:11435").rstrip("/")

        if self.use_transformer:
            try:
                status = requests.get(f"{self.transformer_host}/health", timeout=3).json()
            except requests.RequestException:
                status = {"loaded": False}
            if not status.get("loaded") or status.get("model") != self.model:
                if not fallback:
                    raise RuntimeError(
                        f"Fine-tuned FunctionGemma is not loaded at {self.transformer_host}; "
                        "run python -m finetune.sync after the CUDA router service starts."
                    )
                print(f"Fine-tuned router '{self.model}' is not loaded; using '{FALLBACK_MODEL}'.")
                self.model = FALLBACK_MODEL
                self.use_transformer = False
            else:
                print(f"Fine-tuned FunctionGemma is loaded on {status.get('device')}.")

        if not self.use_transformer:
            installed_models = [model["model"] for model in client.list()["models"]]
            if self.model in FINETUNED_MODELS and self.model not in installed_models:
                # a trained router is synced to the CUDA Transformers service
                if not fallback:
                    raise RuntimeError(f"'{self.model}' is not available; run python -m finetune.sync")
                print(f"Trained router '{self.model}' is not available; using '{FALLBACK_MODEL}'.")
                self.model = FALLBACK_MODEL
            if self.model not in installed_models:
                print(f"Model '{self.model}' not found. Downloading...")
                client.pull(self.model)
                print(f"Decision model '{self.model}' downloaded.")
            else:
                print(f"Decision model '{self.model}' is available.")

        # All FunctionGemma variants receive the same minimal prompt used in
        # fine-tuning. The model's tool call is the routing decision.
        self.system_prompt = FINETUNED_PROMPT

    # ------------------------------------------------------------------
    # FunctionGemma inference
    # ------------------------------------------------------------------

    def _generate(self, query):
        messages = [
            {"role": "developer", "content": self.system_prompt},
            {"role": "user", "content": query},
        ]
        if self.use_transformer:
            response = requests.post(
                f"{self.transformer_host}/api/chat",
                json={
                    "model": self.model,
                    "messages": messages,
                    "tools": TOOLS,
                    "options": {"temperature": 0, "num_predict": self.num_predict},
                },
                timeout=180,
            )
            response.raise_for_status()
            message = response.json().get("message", {})
            calls = message.get("tool_calls") or []
            if not calls:
                return message.get("content") or ""
            call = calls[0]["function"]
            args = ", ".join(
                f"{key}:<escape>{value}<escape>" for key, value in (call.get("arguments") or {}).items()
            )
            return f"call:{call['name']}{{{args}}}"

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

        if name == LLM_ANSWER:
            return {"tool": LLM_ANSWER}

        query = args.pop("query", "")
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
        """
        # Open the step before the model runs, so its time is measured.
        if trace is not None:
            trace.step("Route query")

        raw = self._generate(query)
        decision = self._parse(raw)
        parsed_ok = decision is not None

        if decision is None:
            decision = {"tool": LLM_ANSWER}

        # The mode decides which retriever counts most in the fusion
        # (mode_weights in config/fusion.yaml).
        if decision["tool"] == SEARCH_DB:
            decision["mode"] = search_mode(decision.get("query"), decision.get("filters"))

        if trace is not None:
            trace.add(
                router_raw=raw,
                parsed=parsed_ok,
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
