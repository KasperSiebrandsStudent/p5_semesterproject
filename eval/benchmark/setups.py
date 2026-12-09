"""The setups a benchmark compares.

A *setup* is a whole pipeline: which model routes and which model writes the
answer (config/eval.yaml, benchmark.setups):

    default   FunctionGemma routes, gpt-oss:20b answers   (the chat today)
    gpt_oss   gpt-oss:20b routes and answers
    small     a small language model (Gemma 4 E4B) routes and answers

A *variant* is a setup with the settings of one experiment on top:

    retrievers    hybrid (both searches), bm25 (keyword only) or dense (meaning only)  - the ablation
    search_limit  how many programmes each search returns per broadcaster
    final_limit   how many programmes the answer gets after the fusion (RRF)
    rules         whether the keyword rules of models/router_rules.py correct the router
    bm25_drop     a metadata field the keyword search ignores (weight 0): which fields help finding
    context_drop  a group of metadata the answer model does not get (retrieval/bm25.py
                  CONTEXT_GROUPS): which fields help answering

The command line gives a list for each, and every combination is run, so
"--setups default,small --retrievers hybrid,bm25" runs four variants. The
suite (eval/benchmark/suite.py) runs one list at a time instead.
"""

import itertools
from contextlib import contextmanager

from config import load_yaml

RETRIEVERS = {"hybrid": ("bm25", "dense"), "bm25": ("bm25",), "dense": ("dense",)}
SETTINGS = load_yaml("eval.yaml")["benchmark"]


def chat_defaults():
    """The limits the chat runs with, so a variant can say what it changed."""
    return {"search_limit": load_yaml("index_method_settings.yaml")["limit_per_source"],
            "final_limit": load_yaml("fusion.yaml")["final_results"]}


def bm25_fields():
    """The metadata fields the keyword search weighs (config/index_method_settings.yaml)."""
    from retrieval.bm25_core import has_method
    fields = load_yaml("index_method_settings.yaml")["search_fields"]
    return [name for name, config in fields.items() if has_method(config, "bm25")]


def context_groups():
    from retrieval.bm25 import CONTEXT_GROUPS
    return list(CONTEXT_GROUPS)


def variants(setups, retrievers=("hybrid",), search_limits=(None,), final_limits=(None,), rules=(False,),
             bm25_drops=(None,), context_drops=(None,)):
    """Every combination of the lists, each with a readable name.

    None for a limit or a dropped field means: as the chat runs. The name only
    mentions what differs from the chat, e.g. "small", "default|bm25|search=20"
    or "default|no-bm25:title", so the same pipeline always has the same name.
    """
    known = SETTINGS["setups"]
    for name in setups:
        if name not in known:
            raise ValueError(f"unknown setup {name!r}; config/eval.yaml has {sorted(known)}")
    for retriever in retrievers:
        if retriever not in RETRIEVERS:
            raise ValueError(f"unknown retrievers {retriever!r}; use {sorted(RETRIEVERS)}")

    for field in bm25_drops:
        if field is not None and field not in bm25_fields():
            raise ValueError(f"unknown BM25 field {field!r}; use {bm25_fields()}")
    for group in context_drops:
        if group is not None and group not in context_groups():
            raise ValueError(f"unknown context group {group!r}; use {context_groups()}")

    defaults = chat_defaults()
    result = []
    for setup, retriever, search_limit, final_limit, rule, bm25_drop, context_drop in itertools.product(
            setups, retrievers, search_limits, final_limits, rules, bm25_drops, context_drops):
        search_limit = None if search_limit == defaults["search_limit"] else search_limit
        final_limit = None if final_limit == defaults["final_limit"] else final_limit
        parts = [setup]
        if retriever != "hybrid":
            parts.append(retriever)
        if search_limit is not None:
            parts.append(f"search={search_limit}")
        if final_limit is not None:
            parts.append(f"final={final_limit}")
        if rule:
            parts.append("rules")
        if bm25_drop:
            parts.append(f"no-bm25:{bm25_drop}")
        if context_drop:
            parts.append(f"no-context:{context_drop}")
        result.append({
            "name": "|".join(parts),
            "setup": setup,
            "router": known[setup]["router"],
            "router_think": known[setup].get("router_think"),
            "answer_model": known[setup]["answer"],
            "retrievers": retriever,
            "search_limit": search_limit or defaults["search_limit"],
            "final_limit": final_limit or defaults["final_limit"],
            "rules": bool(rule),
            "bm25_drop": bm25_drop,
            "context_drop": context_drop,
        })
    return result


class Routers:
    """Loads each router model once and reuses it for every variant that needs it."""

    def __init__(self):
        self.loaded = {}

    def get(self, name, think=None):
        key = (name, think)
        if key not in self.loaded:
            from models.decision import DecisionModel

            if name == "gemini-decision-1":
                from models.gemini_decision import GeminiDecisionModel
                router = GeminiDecisionModel()
                router.warm_up()
            elif name in ("functiongemma", "functiongemma_base"):
                from models.tool import FINETUNED_PROMPT
                config = load_yaml("decision.yaml")
                model = config["model"] if name == "functiongemma" else config["fallback_model"]
                router = DecisionModel(model=model, num_predict=config.get("num_predict", 96),
                                       think=config.get("think"), fallback=False)
                # The comparison changes weights only: same prompt, role and parser.
                # The flag selects the trained call format, not the model's provenance.
                router.finetuned = True
                router.system_prompt = FINETUNED_PROMPT
            else:
                router = DecisionModel(model=name, num_predict=SETTINGS["llm_router_num_predict"], think=think)
            # Warm inference only: an invalid greeting is not a scored case and
            # must not prevent later questions from recording their own errors.
            if name != "gemini-decision-1":
                router._generate("hi")
            self.loaded[key] = router
        return self.loaded[key]


@contextmanager
def applied(variant, search, router):
    """Switch the pipeline to a variant, and back to the chat's settings afterwards.

    The pipeline reads these values at the moment it runs, so changing them
    here changes what the next question does:
      models.llm.MODEL                          the model of every LLM call (answer, follow-up, summary)
      orchestrator.nodes.INDEX_METHOD_CONFIG    limit_per_source: programmes per search and broadcaster
      retrieval.bm25.FINAL_RESULTS              programmes passed to the answer after fusion
      search.retrievers                         which searches rank (the ablation)
      router.use_rules                          the keyword rules after the router
      the BM25 field weights of every index     a dropped field weighs 0
      retrieval.bm25.HIDDEN_CONTEXT_FIELDS      metadata left out of the answer's context
    """
    from models import llm
    from orchestrator import nodes
    from retrieval import bm25 as retrieval_bm25

    saved = (llm.MODEL, nodes.INDEX_METHOD_CONFIG["limit_per_source"], retrieval_bm25.FINAL_RESULTS,
             search.retrievers, router.use_rules, retrieval_bm25.HIDDEN_CONTEXT_FIELDS)
    weights = []  # (field dict, weight) of every index, to put back
    try:
        if variant.get("bm25_drop"):
            for index in (getattr(search, "indexes", None) or {}).values():
                field = (getattr(index, "fields", None) or {}).get(variant["bm25_drop"])
                if field is not None:
                    weights.append((field, field["weight"]))
                    field["weight"] = 0.0
        if variant.get("context_drop"):
            retrieval_bm25.HIDDEN_CONTEXT_FIELDS = retrieval_bm25.CONTEXT_GROUPS[variant["context_drop"]]
        if llm.MODEL != variant["answer_model"]:
            llm.MODEL = variant["answer_model"]
            llm.ensure_model()  # pulls the model if the server does not have it
        nodes.INDEX_METHOD_CONFIG["limit_per_source"] = variant["search_limit"]
        retrieval_bm25.FINAL_RESULTS = variant["final_limit"]
        search.retrievers = RETRIEVERS[variant["retrievers"]]
        router.use_rules = variant["rules"]
        yield
    finally:
        (llm.MODEL, nodes.INDEX_METHOD_CONFIG["limit_per_source"], retrieval_bm25.FINAL_RESULTS,
         search.retrievers, router.use_rules, retrieval_bm25.HIDDEN_CONTEXT_FIELDS) = saved
        for field, weight in weights:
            field["weight"] = weight
