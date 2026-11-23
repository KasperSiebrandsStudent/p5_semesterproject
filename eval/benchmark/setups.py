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

The command line gives a list for each, and every combination is run, so
"--setups default,small --retrievers hybrid,bm25" runs four variants.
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


def variants(setups, retrievers=("hybrid",), search_limits=(None,), final_limits=(None,), rules=(False,)):
    """Every combination of the lists, each with a readable name.

    None for a limit means: the chat's own value. The name only mentions what
    differs from the chat, e.g. "small" or "default|bm25|search=20".
    """
    known = SETTINGS["setups"]
    for name in setups:
        if name not in known:
            raise ValueError(f"unknown setup {name!r}; config/eval.yaml has {sorted(known)}")
    for retriever in retrievers:
        if retriever not in RETRIEVERS:
            raise ValueError(f"unknown retrievers {retriever!r}; use {sorted(RETRIEVERS)}")

    defaults = chat_defaults()
    result = []
    for setup, retriever, search_limit, final_limit, rule in itertools.product(
            setups, retrievers, search_limits, final_limits, rules):
        parts = [setup]
        if retriever != "hybrid":
            parts.append(retriever)
        if search_limit is not None:
            parts.append(f"search={search_limit}")
        if final_limit is not None:
            parts.append(f"final={final_limit}")
        if rule:
            parts.append("rules")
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
        })
    return result


class Routers:
    """Loads each router model once and reuses it for every variant that needs it."""

    def __init__(self):
        self.loaded = {}

    def get(self, name, think=None):
        key = (name, think)
        if key not in self.loaded:
            from models.decision import DecisionModel, load_decision_model

            if name == "functiongemma":
                router = load_decision_model()  # the router of the chat (config/decision.yaml)
            else:
                router = DecisionModel(model=name, num_predict=SETTINGS["llm_router_num_predict"], think=think)
            router.route("hi")  # load the weights now, so the first question is not slower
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
    """
    from models import llm
    from orchestrator import nodes
    from retrieval import bm25 as retrieval_bm25

    saved = (llm.MODEL, nodes.INDEX_METHOD_CONFIG["limit_per_source"], retrieval_bm25.FINAL_RESULTS,
             search.retrievers, router.use_rules)
    try:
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
         search.retrievers, router.use_rules) = saved
