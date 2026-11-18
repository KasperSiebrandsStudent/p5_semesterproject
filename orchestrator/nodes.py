"""Graph nodes.

Each node is a method on `Nodes`. It reads from the state, does one step of
the old pipeline, and returns a dict with the keys it updates.

The heavy objects (BM25 indexes, decision model) are held by the Nodes
instance, not by the state, so the state stays small and easy to inspect.
"""

from config import load_yaml
from models.generation import generate_llm_answer
from models.tool import LLM_ANSWER
from retrieval.fusion import DEFAULT_MODE, mode_weights, reciprocal_rank_fusion
from retrieval.bm25 import (
    RRF_K,
    fuse,
    format_for_llm,
    write_answer,
    verify,
    semantic_faithfulness,
    show_summary,
)

from orchestrator.printing import print_search_plan, print_search_results
from orchestrator.state import OrchestratorState

ORCHESTRATOR_CONFIG = load_yaml("orchestrator.yaml")
INDEX_METHOD_CONFIG = load_yaml("index_method_settings.yaml")

PRINT_SEARCH = ORCHESTRATOR_CONFIG["print_search"]
DIRECT_PROMPT = ORCHESTRATOR_CONFIG["direct_prompt"]


class Nodes:
    def __init__(self, bm25_search, decision_model):
        self.bm25_search = bm25_search
        self.decision_model = decision_model

    # Routing
    def route(self, state: OrchestratorState):
        trace = state["trace"]

        # decision_model.route() opens the "Route query" step itself.
        route = self.decision_model.route(state["query"], trace)
        trace.add(route=route)

        return {
            "route": route,
            "keywords": route.get("query"),
            "filters": route.get("filters") or {},
        }

    # Direct answer branch
    def direct_answer(self, state: OrchestratorState):
        """Return a routing clarification or stream a direct answer."""
        trace = state["trace"]
        trace.step("Direct answer")

        # Live TV questions are not answered here: FunctionGemma sends them to
        # search_db with a live constraint, and the live schedule is searched
        # in the database like any other programme.
        answer = state["route"].get("answer") or generate_llm_answer(
            system_prompt=DIRECT_PROMPT,
            user_input=state["query"],
            trace=trace,
        )

        trace.mark("llm_answer_done")
        trace.add(answer=answer, route=LLM_ANSWER)

        return {"answer": answer}

    # Search branch
    def prepare_search(self, state: OrchestratorState):
        trace = state["trace"]
        keywords = state["keywords"]
        filters = state["filters"]

        trace.step("Search database")
        print(
            f"Searching: {keywords}"
            + (f" | filters: {filters}" if filters else "")
        )

        filled = self.decision_model.build_filled(keywords, filters)
        trace.add(keywords=keywords, filters=filters, filled=filled)

        return {"filled": filled}

    def search_plan(self, state: OrchestratorState):
        state["trace"].step("Build search plan")
        print_search_plan(state["filled"], self.bm25_search)
        return {}

    def bm25_search_node(self, state: OrchestratorState):
        trace = state["trace"]
        trace.step("BM25 database search")

        route = state.get("route") or {}
        mode = route.get("mode") or DEFAULT_MODE
        extra = {key: route[key] for key in ("programme_title", "include_live") if key in route}
        per_source_rankings = self.bm25_search.search_rankings(
            state["filled"],
            limit_per_source=INDEX_METHOD_CONFIG["limit_per_source"],
            source_constraints=state["filters"].get("source"),
            mode=mode,
            **extra,
        )
        per_source = {
            source: branches["rrf"]
            for source, branches in per_source_rankings.items()
        }

        # Keep the individual retrieval branches from this same chat query so
        # evaluation never runs a second, differently interpreted query.
        evaluation_k = int(load_yaml("eval.yaml").get("dcg_k", 10))
        evaluation_query = state.get("keywords") or state["query"]
        retrieval_rankings = {}
        for method in ("bm25", "dense", "rrf"):
            source_lists = [
                branches[method]
                for branches in per_source_rankings.values()
                if branches[method]
            ]
            merged = reciprocal_rank_fusion(
                *source_lists, k=RRF_K, limit=evaluation_k,
                query=evaluation_query,
            ) if source_lists else []
            retrieval_rankings[method] = [
                {"uid": movie["uid"], "title": movie.get("title") or "Untitled programme",
                 "source": movie.get("source") or movie.get("source_psm") or ""}
                for _score, movie in merged
            ]

        trace.mark("database_search_done")
        trace.add(
            mode=mode,
            fusion_weights=mode_weights(mode),
            results_per_source={s: len(h) for s, h in per_source.items()},
            retrieval_rankings=retrieval_rankings,
        )

        if PRINT_SEARCH:
            trace.step("Print search results")
            print_search_results(per_source)

        return {"per_source": per_source}

    def decide(self, state: OrchestratorState):
        trace = state["trace"]
        trace.step("Decision model")

        # Hook: filter or transform raw hits before fusion.
        per_source = self.decision_model.decide(state["per_source"])

        trace.add(
            results_per_source={s: len(h) for s, h in per_source.items()}
        )

        return {"per_source": per_source}

    def fuse_results(self, state: OrchestratorState):
        trace = state["trace"]
        trace.step("Fuse results")

        entries = fuse(state["per_source"], trace, query=state.get("keywords") or state["query"])
        trace.add(entries_count=len(entries))

        return {"entries": entries}

    def format_context(self, state: OrchestratorState):
        trace = state["trace"]
        trace.step("Format LLM context")

        route = state.get("route") or {}
        context = format_for_llm(
            state["entries"],
            search_query=route.get("query"),
            filters=route.get("filters"),
        )
        trace.add(context_length=len(context))

        return {"context": context}

    def no_results(self, state: OrchestratorState):
        answer = "I couldn't find any programmes that match your request."
        print(f"\n{answer}")
        state["trace"].add(route="search_db", answer=answer, result="no hits")
        return {"answer": answer}

    def llm_rewrite(self, state: OrchestratorState):
        """Written from the database results only; streamed by ask_llm."""
        trace = state["trace"]

        answer = write_answer(
            state["query"],
            state["context"],
            trace,
            feedback="",
        )

        trace.mark("llm_answer_done")
        trace.add(answer=answer)

        return {"answer": answer}

    def verify_answer(self, state: OrchestratorState):
        trace = state["trace"]
        trace.step("Verify answer")

        report = verify(state["answer"], state["entries"], trace)
        return {"report": report}

    def semantic_faithfulness(self, state: OrchestratorState):
        trace = state["trace"]
        scores = semantic_faithfulness(
            state["answer"],
            state["entries"],
            trace,
        )
        return {"semantic_scores": scores}

    def summary(self, state: OrchestratorState):
        trace = state["trace"]
        trace.step("Show summary")

        # The answer was already streamed, so only sources and checks print.
        show_summary(
            state["report"],
            state["semantic_scores"],
            state["entries"],
            trace,
        )
        return {}
