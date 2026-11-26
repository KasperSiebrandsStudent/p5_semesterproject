"""Run one question through the graph and collect what happened.

Nothing is scored here (that is scores.py): this module only turns the
finished trace and state into a plain dict, the "observation", so the scoring
can be tested without any model.
"""

import time


def observe(graph, question, history, response_language=None, write_answer=True):
    """Run the question and return (observation, history turn for the next question of the chat).

    write_answer=False stops before the answer model (orchestrator answer_query): the
    observation then has the route, the programmes and the context, no answer, and
    "answer_skipped" is True. The history turn is None, since there is no reply.

    history is a list of (question, reply) pairs, where the reply of a search
    carries its search details, exactly as the chat page sends them.
    response_language is the reply language chosen in the chat (None: not chosen).
    """
    from orchestrator.graph import answer_query

    started = time.time()
    try:
        trace = answer_query(graph, question, history=list(history), response_language=response_language,
                             write_answer=write_answer)
    except Exception as error:  # preserve failures without throwing away the route/evidence
        trace = getattr(error, "trace", None)
        if trace is not None:
            observation = collect(trace.record, getattr(trace, "state", None) or {}, write_answer)
            observation.pop("details", None)
            return observation, None
        return {"error": repr(error), "timing": {"total_seconds": round(time.time() - started, 3)}}, None

    observation = collect(trace.record, getattr(trace, "state", None) or {}, write_answer)
    if not write_answer:
        observation.pop("details", None)
        return observation, None
    # the next turn gets this answer with its search details, as the chat page sends it
    answer, details = observation["answer"], observation.pop("details", None)
    reply = f"{answer[:3000]}\n\n{details}" if details else answer[:3000]
    return observation, (question, reply)


def collect(record, state, write_answer=True):
    """Everything the scores need, from one finished trace and its final state.

    write_answer=False: the answer was not asked for, so a missing answer is no error
    and the answer's own numbers (citations, similarities, times) are None.
    """
    from eval.executions import STEP_FIELDS, snapshot
    from ui.pipeline import result as page_result, steps, trace_data

    failure = record.get("error") or {}
    errors = [failure["message"]] if failure else []
    router_step = next((step.get("data") or {} for step in record.get("steps", [])
                        if step.get("title") == "Route query"), {})
    try:
        # the same data the chat page gets: cards, metrics, search details
        page = page_result(state, record)
    except Exception as error:
        page, errors = {}, errors + [f"page: {error!r}"]
    try:
        # the same numbers as the "Runs and traces" dashboard: searches, tokens per step
        measured = snapshot(record["query"], steps(record, fields=STEP_FIELDS), "error" if failure else "complete",
                            record["timing"]["total_seconds"], operations=list(record.get("operations", [])),
                            recorded=True)["metrics"]
    except Exception as error:
        measured, errors = {}, errors + [f"metrics: {error!r}"]

    answer = state.get("answer") or record.get("answer") or ""
    if not answer.strip() and not failure and write_answer:
        errors.append("empty answer: the pipeline returned no visible response")
    route = state.get("route") or {}
    entries = state.get("entries") or []
    metrics = page.get("metrics") or {}
    calls = [event for event in record.get("operations", []) if event.get("kind") == "call"]

    def programme(movie):
        # the facts a grader needs to check the answer against (eval/benchmark/grading.py)
        return {"uid": movie.get("uid"), "title": movie.get("title"),
                "source": movie.get("source") or str(movie.get("uid") or "").split(":")[0] or None,
                "description": movie.get("description") or None,
                "genres": movie.get("genres"), "duration": movie.get("duration"),  # seconds
                "year": (movie.get("releaseDate") or "")[:4] or None,
                "audio_languages": movie.get("audio_languages"),
                "subtitle_languages": movie.get("subtitle_languages"),
                "channel": movie.get("channel"), "start_time": movie.get("start_time"),
                "end_time": movie.get("end_time")}

    # which way the question went through the graph
    if failure.get("code") == "invalid_router_output":
        path = "routing_error"
    elif route.get("tool") != "search_db":
        path = "direct_answer"
    elif not entries:
        path = "no_results"
    else:
        path = "search"

    skipped = not write_answer
    return {
        "answer": None if skipped else answer,
        "answer_skipped": skipped,
        # the exact text the answer model got about the programmes (orchestrator format_context)
        "context": state.get("context") or None,
        "route": {key: route.get(key) for key in ("tool", "query", "filters", "programme_title", "mode")},
        "path": path,
        "error_code": failure.get("code"),
        "error_details": failure or None,
        "router_raw": router_step.get("router_raw"),
        "router_parsed": router_step.get("parsed"),
        "router_response": router_step.get("router_response"),
        "resolved_query": state.get("resolved_query"),
        "rewritten": bool(state.get("resolved_query")) and state.get("resolved_query") != record["query"],
        # the programmes given to the answer, in order (what the LLM saw)
        "found": [programme(entry["movie"]) for entry in entries],
        # Preserve the actual source text for manual claim support review.
        "evidence": state.get("context"),
        # the programmes the answer cited (the cards the user saw)
        "shown": [{"uid": p.get("uid"), "title": p.get("title"), "source": p.get("source")}
                  for p in page.get("programmes") or []],
        # the fused top list before the final cut, for ranking metrics at a fixed depth
        "ranking": (trace_data(record, "retrieval_rankings") or {}).get("rrf") or [],
        "citations": {} if skipped else metrics.get("citations") or {},
        "requirements_share": (metrics.get("requirements") or {}).get("share"),
        "question_answer_similarity": None if skipped else metrics.get("question_answer"),
        "answer_programmes_similarity": None if skipped else metrics.get("answer_programmes"),
        "llm_calls": len(calls),
        "searches": measured.get("searches"),
        "input_tokens": measured.get("input_tokens"),
        "output_tokens": measured.get("output_tokens"),
        "token_stages": measured.get("token_stages") or {},
        "timing": timing(record, write_answer),
        "details": page.get("details"),
        "error": "; ".join(errors) or None,
    }


def components(record):
    """Every step of the pipeline with when it started and ended, in seconds from the question.

    The steps are the graph's components in the order they ran (route, search, fusion,
    answer, checks ...). A step that runs twice (a retry) is listed twice.
    """
    t = record.get("timing") or {}
    return [{"component": step["title"], "start": step.get("start"), "end": step.get("end"),
             "seconds": step["seconds"]} for step in t.get("steps", [])]


ROUTER_STEPS = ("Route query",)
ANSWER_STEPS = ("Write answer", "Direct answer")


def model_ttft(record):
    """(router, answer model) time to first token of one question, from the model calls of the trace.

    A call belongs to the step it ran in; when a step calls twice (a retry) the last call counts.
    """
    steps = record.get("steps") or []

    def step_of(event):
        number = event.get("step")
        return steps[number - 1]["title"] if isinstance(number, int) and 0 < number <= len(steps) else None

    calls = [event for event in record.get("operations", [])
             if event.get("kind") == "call" and event.get("ttft_seconds") is not None]
    router = [event["ttft_seconds"] for event in calls if step_of(event) in ROUTER_STEPS]
    answer = [event["ttft_seconds"] for event in calls if step_of(event) in ANSWER_STEPS]
    return (router[-1] if router else None), (answer[-1] if answer else None)


def component_totals(parts):
    """Seconds per component for the whole question (a step that ran twice is added up)."""
    totals = {}
    for part in parts:
        totals[part["component"]] = round(totals.get(part["component"], 0) + part["seconds"], 4)
    return totals


def timing(record, write_answer=True):
    """Seconds per part of the pipeline, from the finished trace.

    Without an answer there is no time to the answer: query_to_answer_seconds is None
    (total_seconds is then the time until the programmes were ready).
    """
    t = record.get("timing") or {}
    parts = components(record)
    # a step that runs more than once (a second search, a retried answer) is added up, not overwritten
    steps = component_totals(parts)
    marks = t.get("marks", {})
    called, writing = marks.get("llm_called"), marks.get("llm_start_writing")
    # from the question until the answer is written, before the checks that follow it
    done = next((marks[name] for name in ("llm_done_writing", "llm_answer_done") if marks.get(name) is not None),
                t.get("total_seconds")) if write_answer else None
    router_ttft, answer_ttft = model_ttft(record)
    return {
        "started_at": record.get("started_at"),
        "components": parts,
        "component_seconds": steps,
        "query_to_answer_seconds": done,
        "total_seconds": t.get("total_seconds"),
        # time to first token of the models themselves (Ollama: loading and reading the prompt)
        "router_ttft_seconds": router_ttft,
        "answer_ttft_seconds": answer_ttft,
        "follow_up_seconds": steps.get("Resolve follow-up"),
        "route_seconds": steps.get("Route query"),
        "search_seconds": steps.get("BM25 database search"),
        "fusion_seconds": steps.get("Merge sources", steps.get("Fuse results")),
        "answer_seconds": (round(sum(steps[name] for name in ANSWER_STEPS if name in steps), 4)
                           if any(name in steps for name in ANSWER_STEPS) else None),
        "check_seconds": steps.get("Check citations"),
        # from the question until the first word of the answer streams: what the user waits
        "first_token_seconds": writing,
        # how long the answer model needed before its first word
        "llm_wait_seconds": round(writing - called, 4) if called is not None and writing is not None else None,
    }
