"""LangGraph wiring for the orchestrator.

                      START
                        |
                      route
                  /            \\
         direct_answer       prepare_search
              |                    |
             END       (PRINT_SEARCH?) -> search_plan
                                   \\       /
                                   bm25_search
                                        |
                                     decide
                                        |
                                  fuse_results
                                        |
                                 format_context
                                  /           \\
                          (no entries)      llm_rewrite
                               |                |
                          no_results       verify_answer
                               |                |
                              END             semantic_faithfulness
                                                |
                                             summary
                                                |
                                               END

The graph runs once from top to bottom: a question is searched one time, and
there is no loop back to the search.
"""

from langgraph.graph import END, START, StateGraph

from eval.tracing import Trace
from models.tool import LLM_ANSWER
from models.output_errors import record_failure

from orchestrator.nodes import Nodes, PRINT_SEARCH
from orchestrator.state import OrchestratorState



# after_route() decides whether to go to the direct answer branch or to the search branch.
# Without an answer (the benchmark's routing-only pipelines) a direct answer stops here.
def after_route(state: OrchestratorState) -> str:
    if state["route"]["tool"] == LLM_ANSWER:
        return "direct_answer" if state.get("write_answer", True) else END
    return "prepare_search"


# after_prepare() decides whether to go to the search plan node or directly to the BM25 search node.
def after_prepare(state: OrchestratorState) -> str:
    return "search_plan" if PRINT_SEARCH else "bm25_search"

# after_context() decides whether to write the answer or say nothing was found.
# Without an answer the search ends here: the programmes and the context are known.
def after_context(state: OrchestratorState) -> str:
    if not state.get("write_answer", True):
        return END
    return "llm_rewrite" if state["entries"] else "no_results"



# Graph builder
def build_graph(bm25_search, decision_model):
    """Compile the orchestrator graph.

    `decision_model` is whatever does the routing: FunctionGemma normally,
    or the LLM router in benchmark mode.
    """
    # Create the nodes and the graph
    nodes = Nodes(bm25_search, decision_model)
    graph = StateGraph(OrchestratorState)

    def add_node(name, function):
        def tracked(state):
            # Preserve the last successful state if a later model call fails.
            trace = state["trace"]
            trace.state = dict(state)
            update = function(state)
            trace.state = {**state, **update}
            return update
        graph.add_node(name, tracked)

    # Add nodes
    add_node("route", nodes.route)
    add_node("direct_answer", nodes.direct_answer)
    add_node("prepare_search", nodes.prepare_search)
    add_node("search_plan", nodes.search_plan)
    add_node("bm25_search", nodes.bm25_search_node)
    add_node("decide", nodes.decide)
    add_node("fuse_results", nodes.fuse_results)
    add_node("format_context", nodes.format_context)
    add_node("no_results", nodes.no_results)
    add_node("llm_rewrite", nodes.llm_rewrite)
    add_node("verify_answer", nodes.verify_answer)
    add_node("semantic_faithfulness", nodes.semantic_faithfulness)
    add_node("summary", nodes.summary)

    # Add edges
    graph.add_edge(START, "route")
    graph.add_conditional_edges(
        "route",
        after_route,
        ["direct_answer", "prepare_search", END],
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
        ["llm_rewrite", "no_results", END],
    )
    graph.add_edge("no_results", END)

    graph.add_edge("llm_rewrite", "verify_answer")
    graph.add_edge("verify_answer", "semantic_faithfulness")
    graph.add_edge("semantic_faithfulness", "summary")
    graph.add_edge("summary", END)

    return graph.compile()


# ---------------------------------------------------------------------------
# Run one query
# ---------------------------------------------------------------------------

# Run one query through the graph.
def answer_query(graph, query, history=None, history_summary="", viewer_country=None, response_language=None,
                 write_answer=True):
    """Run one query through the graph. Returns the finished trace.

    write_answer=False stops after the routing (direct answer) or after the
    context is formatted (search): no answer model, no answer checks. The
    benchmark uses it for pipelines scored on routing and search only.
    """

    # Create the trace first so total timing includes routing.
    trace = Trace(query)

    # capture: record the model calls and searches (tokens, timings) in this trace
    try:
        with trace.capture():
            state = graph.invoke({
                "query": query, "trace": trace, "history": history or [],
                "history_summary": history_summary,
                "viewer_country": viewer_country, "response_language": response_language,
                "write_answer": write_answer,
            })
    except Exception as error:
        record_failure(trace, error)
        trace.finish()
        error.trace = trace
        raise
    trace.record["answer"] = state.get("answer")
    trace.state = state  # the final state, for eval/benchmark.py
    trace.history_summary = state.get("history_summary", "")

    trace.finish()
    return trace
