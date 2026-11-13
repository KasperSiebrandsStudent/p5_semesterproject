"""Shared state that flows through the graph.

Every node receives the full state and returns a dict with only the keys it
changes. LangGraph merges that dict into the state.
"""

from typing import Any, TypedDict


class OrchestratorState(TypedDict, total=False):
    # Input
    query: str
    trace: Any            # eval.tracing.Trace for this query

    # Routing (FunctionGemma / benchmark LLM)
    route: dict           # {"tool": ..., "query": ..., "filters": ...}
    keywords: str
    filters: dict

    # Search pipeline
    filled: list          # (spec, value) pairs from decision_model.build_filled
    per_source: dict      # {source: [(score, movie), ...]}
    entries: list         # fused results
    context: str          # text handed to the LLM

    # Output
    answer: str
    report: Any           # verify() result
    semantic_scores: list  # embedding-based faithfulness scores per cited movie