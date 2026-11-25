"""Graph nodes.

Each node is a method on `Nodes`. It reads from the state, does one step of
the old pipeline, and returns a dict with the keys it updates.

The heavy objects (BM25 indexes, decision model) are held by the Nodes
instance, not by the state, so the state stays small and easy to inspect.
"""

import re
from time import perf_counter

from config import load_yaml
from data.psm.normalize import programme_display_title
from models.generation import ask_llm, generate_llm_answer
from models.query_builder import LOCAL, to_time, availability_status
from models.tool import LLM_ANSWER
from models.response_language import response_prompt
from retrieval.explain import branch_ranks, filter_view, merge_funnels, no_results_message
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
from orchestrator.state import MAX_HISTORY_SUMMARY_CHARS, RECENT_CHAT_TURNS, OrchestratorState

ORCHESTRATOR_CONFIG = load_yaml("orchestrator.yaml")
INDEX_METHOD_CONFIG = load_yaml("index_method_settings.yaml")

PRINT_SEARCH = ORCHESTRATOR_CONFIG["print_search"]
DIRECT_PROMPT = ORCHESTRATOR_CONFIG["direct_prompt"]
FOLLOW_UP_PROMPT = ORCHESTRATOR_CONFIG["follow_up_prompt"]
HISTORY_SUMMARY_PROMPT = ORCHESTRATOR_CONFIG["history_summary_prompt"].format(
    max_history_summary_chars=MAX_HISTORY_SUMMARY_CHARS,
)
WATCH_REFERENCE = re.compile(r"\b((?:watch|stream)\s+)(?:that one|this one|it)\b", re.IGNORECASE)
WATCH_REQUEST_PREFIX = re.compile(
    r"(?:(?:ok(?:ay)?|but|and)\b[\s,]*)*(?:(?:where\s+)?can\s+i|i\s+(?:would like|want)\s+to)\s+",
    re.IGNORECASE,
)
NUMBERED_CARD = re.compile(r"\d+\. (.+?) \([^\n()]+\):")


def resolve_watch_reference(query, history):
    """Use a previously named result to resolve a singular viewing reference."""
    reference = WATCH_REFERENCE.search(query)
    if not history or not reference or not WATCH_REQUEST_PREFIX.fullmatch(query[:reference.start()]):
        return None

    previous_question = history[-1][0]
    for _, reply in reversed(history):
        _, header, cards = reply.partition("\nShown to the user as numbered cards, in this order:\n")
        if not header:
            continue

        titles = set()
        for line in cards.splitlines():
            card = NUMBERED_CARD.match(line)
            if not card:
                break
            title = card[1]
            if re.search(rf"(?<!\w){re.escape(title)}(?!\w)", previous_question, re.IGNORECASE):
                titles.add(title)
        if len(titles) == 1:
            title, = titles
            return WATCH_REFERENCE.sub(lambda match: match[1] + title, query)
        break
    return None


def result_lists(per_source):
    """Capture the ordered candidates actually passed between graph nodes."""
    return {source: [{"uid": movie.get("uid"), "title": movie.get("title") or "Untitled programme"}
                     for _score, movie in hits]
            for source, hits in per_source.items()}


class Nodes:
    def __init__(self, bm25_search, decision_model):
        self.bm25_search = bm25_search
        self.decision_model = decision_model

    # Routing
    def route(self, state: OrchestratorState):
        trace = state["trace"]
        query = state["query"]
        history = state.get("history") or []
        history_summary = state.get("history_summary") or ""
        older_turns = history[:-RECENT_CHAT_TURNS]
        if older_turns:
            trace.step("Summarize earlier turns")
            updated_summary = ask_llm(
                system_prompt=HISTORY_SUMMARY_PROMPT,
                user_input="Update the running conversation summary.",
                history=older_turns,
                history_summary=history_summary,
                quiet=True,
            ).strip()
            if not updated_summary:
                older_text = "\n".join(
                    f"User: {question}\nAssistant: {reply}" for question, reply in older_turns
                )
                updated_summary = f"{history_summary}\n{older_text}".strip()[-MAX_HISTORY_SUMMARY_CHARS:]
            history_summary = updated_summary[:MAX_HISTORY_SUMMARY_CHARS]
            history = history[-RECENT_CHAT_TURNS:]

        if history or history_summary:
            trace.step("Resolve follow-up")
            rewritten = resolve_watch_reference(query, history)
            if rewritten is None:
                rewritten = ask_llm(
                    system_prompt=FOLLOW_UP_PROMPT,
                    user_input=query,
                    history=history,
                    history_summary=history_summary,
                    quiet=True,
                ).strip()
            if rewritten:
                query = rewritten
            trace.add(resolved_query=query)

        # decision_model.route() opens the "Route query" step itself.
        route = self.decision_model.route(query, trace)
        trace.add(route=route)
        if state.get("response_language"):
            trace.add(response_language=state["response_language"])

        return {
            "route": route,
            "resolved_query": query,
            "history": history,
            "history_summary": history_summary,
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
            system_prompt=response_prompt(DIRECT_PROMPT, state.get("response_language")),
            user_input=state["query"],
            trace=trace,
            history=state.get("history") or (),
            history_summary=state.get("history_summary") or "",
            **({"response_language": state["response_language"]} if state.get("response_language") else {}),
        )

        if state["route"].get("answer"):
            answer = self.localize_answer(answer, state)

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
        if state.get("viewer_country"):
            filled.append(({"mode": "availability", "field": "publication_region"}, state["viewer_country"]))
        route = state["route"]
        if route.get("programme_title"):
            methods = ["Catalogue title lookup", "Guide title lookup"]
        elif filters.get("live"):
            methods = ["Programme guide"]
        else:
            text_search = any(spec.get("mode") == "search" for spec, _ in filled)
            methods = ["BM25" if text_search else "Catalogue filters"]
            if getattr(self.bm25_search, "dense", False):
                methods.append("Dense retrieval")
            if route.get("include_live"):
                methods.append("Programme guide")
        sources = [source for source in self.bm25_search.indexes
                   if not filters.get("source") or source.casefold() == str(filters["source"]).casefold()]
        trace.add(keywords=keywords, filters=filters, filled=filled, plan={
            "query": route.get("programme_title") or keywords,
            "filters": filters,
            "providers": sources,
            "methods": methods,
            "limit_per_provider": INDEX_METHOD_CONFIG["limit_per_source"],
            "ranking_mode": route.get("mode"),
        })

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
        started = perf_counter()
        per_source_rankings = self.bm25_search.search_rankings(
            state["filled"],
            limit_per_source=INDEX_METHOD_CONFIG["limit_per_source"],
            source_constraints=state["filters"].get("source"),
            mode=mode,
            **extra,
        )
        retrieval_seconds = perf_counter() - started
        # Keep retrieval rankings intact, but make date-only episode titles
        # understandable wherever candidates are shown or sent to the writer.
        per_source_rankings = {
            source: {branch: [(score, dict(movie, title=programme_display_title(movie),
                                           availability_status=availability_status(movie, state['viewer_country'])
                                           if state.get('viewer_country') else 'unknown'))
                              for score, movie in hits] if isinstance(hits, list) else hits
                     for branch, hits in branches.items()}  # "relevance" is a dict, not a list of hits
            for source, branches in per_source_rankings.items()
        }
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

        # for the page: how the constraints narrowed each broadcaster, and where
        # each programme ranked in keyword and meaning search (retrieval/explain.py)
        funnel = None
        if hasattr(self.bm25_search, "filter_funnel") and not route.get("programme_title"):
            try:
                funnel = merge_funnels(self.bm25_search.filter_funnel(
                    state["filters"], state["filters"].get("source")))
            except Exception as error:  # an explanation must never stop the answer
                trace.add(filter_funnel_error=repr(error))

        trace.mark("database_search_done")
        guide_events = [event for event in trace.record.get("operations", [])
                        if event.get("kind") == "search" and event.get("name") == "Programme guide"
                        and event.get("step") == len(trace.record["steps"])]
        trace.add(
            live_guide_results={event["provider"]: [
                {"uid": row.get("uid"), "title": row.get("title"), "channel": row.get("channel"),
                 "start_time": row.get("start_time"), "end_time": row.get("end_time")}
                for row in event.get("results", [])] for event in guide_events} if guide_events else None,
            search_results=result_lists(per_source),
            mode=mode,
            fusion_weights=mode_weights(mode),
            results_per_source={s: len(h) for s, h in per_source.items()},
            retrieval_rankings=retrieval_rankings,
            retrieval_seconds=round(retrieval_seconds, 4),
            filter_funnel=funnel,
            branch_ranks=branch_ranks(per_source_rankings),
            filter_view=filter_view(per_source_rankings, state["filters"]),
        )

        if PRINT_SEARCH:
            trace.step("Print search results")
            print_search_results(per_source)

        relevance = {uid: info for branches in per_source_rankings.values()
                     for uid, info in (branches.get("relevance") or {}).items()}
        return {"per_source": per_source, "filter_funnel": funnel, "relevance": relevance}

    def decide(self, state: OrchestratorState):
        trace = state["trace"]
        trace.step("Prepare results for fusion")

        # Hook: filter or transform raw hits before fusion.
        before = result_lists(state["per_source"])
        per_source = self.decision_model.decide(state["per_source"])

        trace.add(
            results_per_source={s: len(h) for s, h in per_source.items()},
            after_filter=sum(map(len, per_source.values())),
            decision_before=before, decision_after=result_lists(per_source),
        )

        return {"per_source": per_source}

    def fuse_results(self, state: OrchestratorState):
        trace = state["trace"]
        trace.step("Fuse results")

        entries = fuse(state["per_source"], trace, query=state.get("keywords") or state["query"],
                       relevance=state.get("relevance"))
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
            response_language=state.get("response_language"),
        )
        trace.add(context_length=len(context))

        return {"context": context}

    def no_results(self, state: OrchestratorState):
        state["trace"].step("No matching programmes")
        # say which requirement removed everything, and what dropping one would give
        answer = no_results_message(state.get("filter_funnel"), state.get("keywords"))
        if state.get("viewer_country"):
            answer += (f" The search excluded programmes known to be unavailable in {state['viewer_country']} "
                       "or expired; programmes with unknown availability were retained.")
        answer = self.localize_answer(answer, state)
        print(f"\n{answer}")
        state["trace"].add(route="search_db", answer=answer, result="no hits")
        return {"answer": answer}

    def llm_rewrite(self, state: OrchestratorState):
        """Written from the database results only; streamed by ask_llm."""
        trace = state["trace"]

        answer = write_answer(
            state["resolved_query"],
            state["context"],
            trace,
            feedback="",
            history=state.get("history") or (),
            history_summary=state.get("history_summary") or "",
            **({"response_language": state["response_language"]} if state.get("response_language") else {}),
        )

        trace.mark("llm_answer_done")
        trace.add(answer=answer)

        return {"answer": answer}

    def localize_answer(self, text, state):
        language = state.get("response_language")
        if not language or language == "en":
            return text
        return ask_llm(
            system_prompt=response_prompt(
                "Translate the supplied answer faithfully. Preserve all facts, numbers, uncertainty, "
                "programme titles, citation IDs and formatting. Do not answer the text as a new question.",
                language,
            ),
            user_input=text, trace=state["trace"], response_language=language,
        )

    def verify_answer(self, state: OrchestratorState):
        trace = state["trace"]
        trace.step("Verify answer")
        answer = state["answer"]
        entries = state["entries"]
        cited = set(re.findall(r"\[([^\]\s]+)\]", answer))
        missing_airings = [
            entry["movie"] for entry in entries
            if entry["movie"].get("live") and entry["movie"].get("uid") not in cited
        ]
        if missing_airings:
            def local_time(value):
                moment = to_time(value)
                return moment.astimezone(LOCAL).strftime("%H:%M") if moment else "unknown time"

            lines = ["", "Additional live channel listings:"]
            for movie in missing_airings:
                lines.append(
                    f"- **{movie.get('title') or 'Untitled programme'}** on "
                    f"{movie.get('channel') or 'an unknown channel'}, "
                    f"{local_time(movie.get('start_time'))}–{local_time(movie.get('end_time'))} "
                    f"local time [{movie['uid']}]"
                )
            answer = answer.rstrip() + "\n" + self.localize_answer("\n".join(lines), state)
            trace.add(answer=answer, completed_live_airings=len(missing_airings))

        report = verify(answer, entries, trace)
        return {"answer": answer, "report": report}

    def semantic_faithfulness(self, state: OrchestratorState):
        trace = state["trace"]
        scores = semantic_faithfulness(state["answer"], state["entries"], trace, state["query"])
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
