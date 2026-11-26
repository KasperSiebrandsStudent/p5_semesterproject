"""Shared state that flows through the graph.

Every node receives the full state and returns a dict with only the keys it
changes. LangGraph merges that dict into the state.
"""

from typing import Any, TypedDict

from config import load_yaml


_ORCHESTRATOR_CONFIG = load_yaml("orchestrator.yaml")
RECENT_CHAT_TURNS = max(1, int(_ORCHESTRATOR_CONFIG.get("recent_chat_turns", 4)))
MAX_HISTORY_SUMMARY_CHARS = max(500, int(_ORCHESTRATOR_CONFIG.get("max_history_summary_chars", 3000)))
# the search details an earlier answer carries in the history (ui/pipeline.py search_details)
MAX_SEARCH_DETAILS_CHARS = 4000


class OrchestratorState(TypedDict, total=False):
    # Input
    query: str
    history: list[tuple[str, str]]
    history_summary: str
    viewer_country: str
    response_language: str
    resolved_query: str
    write_answer: bool    # False: stop before the answer model (benchmark routing/search pipelines)
    trace: Any            # eval.tracing.Trace for this query

    # Routing (FunctionGemma / benchmark LLM)
    route: dict           # {"tool": ..., "query": ..., "filters": ...}
    keywords: str
    filters: dict

    # Search pipeline
    filled: list          # (spec, value) pairs from decision_model.build_filled
    per_source: dict      # {source: [(score, movie), ...]}
    filter_funnel: dict   # how the constraints narrowed the programmes (retrieval/explain.py)
    relevance: dict       # {uid: {cosine, keyword}} for merging the broadcasters (retrieval/bm25.py fuse)
    entries: list         # fused results
    context: str          # text handed to the LLM

    # Output
    answer: str
    report: Any           # verify() result
    semantic_scores: list  # embedding-based faithfulness scores per cited movie
