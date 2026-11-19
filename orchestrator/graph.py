"""LangGraph wiring for the orchestrator.

                      START
                        |
                      route
                  /            \\
         direct_answer       prepare_search <------------------+
              |                    |                           |
             END       (PRINT_SEARCH?) -> search_plan          |
                                   \\       /                   |
                                   bm25_search                 |
                                        |                      |
                                     decide                    |
                                        |                      |
                                  fuse_results                 |
                                        |                      |
                                 format_context                |
                                /       |       \\             |
                      (no entries)  (entries)  (no entries,    |
                            |           |       tries left) -> search_again
                       no_results   llm_rewrite                ^
                            |           |                      |
                           END     verify_answer --------------+
                                        |       (nothing cited, tries left)
                              semantic_faithfulness
                                        |
                                     summary
                                        |
                                       END

search_again asks the LLM for new search words. The database is searched at
most max_search_attempts times (config/orchestrator.yaml).
"""

from langgraph.graph import END, START, StateGraph

from eval.tracing import Trace
from models.tool import LLM_ANSWER

from orchestrator.nodes import MAX_SEARCH_ATTEMPTS, Nodes, PRINT_SEARCH
from orchestrator.state import OrchestratorState



# after_route() decides whether to go to the direct answer branch or to the search branch.
def after_route(state: OrchestratorState) -> str:
    if state["route"]["tool"] == LLM_ANSWER:
        return "direct_answer"
    return "prepare_search"


# after_prepare() decides whether to go to the search plan node or directly to the BM25 search node.
def after_prepare(state: OrchestratorState) -> str:
    return "search_plan" if PRINT_SEARCH else "bm25_search"

# can_search_again() is true when new search words could still help.
# When the requirements alone leave no programmes, other words find nothing either.
def can_search_again(state: OrchestratorState) -> bool:
    funnel = state.get("filter_funnel") or {}
    only_requirements = funnel.get("steps") and not funnel.get("matched")
    return state.get("attempt", 1) < MAX_SEARCH_ATTEMPTS and not only_requirements


# after_context() decides whether to write the answer, search again or say nothing was found.
def after_context(state: OrchestratorState) -> str:
    if state["entries"]:
        return "llm_rewrite"
    return "search_again" if can_search_again(state) else "no_results"


# after_verify() searches again when the answer could use none of the programmes.
def after_verify(state: OrchestratorState) -> str:
    if not state["report"]["cited"] and can_search_again(state):
        return "search_again"
    return "semantic_faithfulness"



# Graph builder
def build_graph(bm25_search, decision_model):
    """Compile the orchestrator graph.

    `decision_model` is whatever does the routing: FunctionGemma normally,
    or the LLM router in benchmark mode.
    """
    # Create the nodes and the graph
    nodes = Nodes(bm25_search, decision_model)
    graph = StateGraph(OrchestratorState)

    # Add nodes
    graph.add_node("route", nodes.route)
    graph.add_node("direct_answer", nodes.direct_answer)
    graph.add_node("prepare_search", nodes.prepare_search)
    graph.add_node("search_plan", nodes.search_plan)
    graph.add_node("bm25_search", nodes.bm25_search_node)
    graph.add_node("decide", nodes.decide)
    graph.add_node("fuse_results", nodes.fuse_results)
    graph.add_node("format_context", nodes.format_context)
    graph.add_node("no_results", nodes.no_results)
    graph.add_node("search_again", nodes.search_again)
    graph.add_node("llm_rewrite", nodes.llm_rewrite)
    graph.add_node("verify_answer", nodes.verify_answer)
    graph.add_node("semantic_faithfulness", nodes.semantic_faithfulness)
    graph.add_node("summary", nodes.summary)

    # Add edges
    graph.add_edge(START, "route")
    graph.add_conditional_edges(
        "route",
        after_route,
        ["direct_answer", "prepare_search"],
    )
    graph.add_edge("direct_answer", END)

    graph.add_conditional_edges(
        "prepare_search",
        after_prepare,
        ["search_plan", "bm25_search"],
    )
    graph.add_edge("search_plan", "bm25_search")
    graph.add_edge("bm25_search", "decide")
    graph.add_edge("decide", "fuse_results")
    graph.add_edge("fuse_results", "format_context")

    graph.add_conditional_edges(
        "format_context",
        after_context,
        ["llm_rewrite", "search_again", "no_results"],
    )
    graph.add_edge("no_results", END)
    graph.add_edge("search_again", "prepare_search")

    graph.add_edge("llm_rewrite", "verify_answer")
    graph.add_conditional_edges(
        "verify_answer",
        after_verify,
        ["search_again", "semantic_faithfulness"],
    )
    graph.add_edge("semantic_faithfulness", "summary")
    graph.add_edge("summary", END)

    return graph.compile()


# ---------------------------------------------------------------------------
# Run one query
# ---------------------------------------------------------------------------

# Run one query through the graph.
def answer_query(graph, query, history=None, history_summary=""):
    """Run one query through the graph. Returns the finished trace."""

    # Create the trace first so total timing includes routing.
    trace = Trace(query)

    state = graph.invoke({
        "query": query, "trace": trace, "history": history or [],
        "history_summary": history_summary,
    })
    trace.record["answer"] = state.get("answer")
    trace.history_summary = state.get("history_summary", "")

    trace.finish()
    return trace
