"""Shared execution snapshots and historical aggregates for the chat UI."""

from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3

from config import load_yaml, project_path

DATABASE = project_path(load_yaml("eval.yaml")["results_dir"]) / "executions.sqlite3"
STAGE_STEPS = {
    "Plan": ("Summarize earlier turns", "Resolve follow-up", "Route query", "Understand intent",
             "Search database", "Build search plan"),
    "Search": ("BM25 database search", "Print search results"),
    "Rank": ("Prepare results for fusion", "Fuse results", "Merge sources", "Format LLM context"),
    "Generate": ("Write answer", "LLM rewrite", "Direct answer", "No matching programmes"),
    "Analyze": ("Verify answer", "Check citations", "Semantic faithfulness", "Show summary"),
}
STAGE_FOR_STEP = {label: stage for stage, labels in STAGE_STEPS.items() for label in labels}
STEP_FIELDS = {
    "error_code", "error_message", "router_response",
    "route", "response_language", "resolved_query", "router_raw", "parsed", "overridden", "plan",
    "results_per_source", "mode", "fusion_weights", "merged", "entries_count",
    "context_length", "cited", "invalid", "uncited", "semantic_faithfulness",
    "query_answer_similarity", "semantic_model", "result", "retrieval_seconds", "after_filter",
    "filter_view", "search_results", "decision_before", "decision_after", "live_guide_results",
    "below_relevance", "merge_floor", "filter_audit", "cited_filter_audit",
}
SIMILARITIES = ("query_result", "answer_result", "query_answer")


def stage_groups(steps, status, active_seconds=None):
    route = next((step["data"].get("route") for step in steps if step["label"] == "Route query"), None)
    stage_names = list(STAGE_STEPS)
    direct = isinstance(route, dict) and route.get("tool") == "llm_answer"

    groups = {stage: [] for stage in stage_names}
    active_stage = STAGE_FOR_STEP.get(steps[-1]["label"], "Plan") if steps else "Plan"
    for index, step in enumerate(steps, start=1):
        stage = STAGE_FOR_STEP.get(step["label"])
        if stage in groups:
            groups[stage].append(dict(step, number=index))
    stages = []
    for stage, children in groups.items():
        active = stage == active_stage
        planned = not direct or stage in ("Plan", "Generate")
        state = ("skipped" if not planned else
                 "failed" if status == "error" and active else
                 "running" if status == "running" and active else
                 "complete" if children else
                 "pending" if status == "running" else "skipped")
        durations = [step["seconds"] for step in children if step["seconds"] is not None]
        if state == "running" and active_seconds is not None:
            durations.append(active_seconds)
        stages.append({"name": stage, "status": state, "planned": planned,
                       "seconds": round(sum(durations), 3) if durations else None, "steps": children})
    return stages


def stage_badges(steps, status, active_seconds=None):
    return [{key: stage[key] for key in ("name", "status", "seconds")}
            for stage in stage_groups(steps, status, active_seconds)]


def snapshot(query, steps, status, elapsed, *, operations=(), error=None, recorded=False):
    stages = stage_groups(steps, status)

    data = {key: value for step in steps for key, value in step["data"].items()}
    searches = [event for event in operations if event["kind"] == "search"]
    calls = [event for event in operations if event["kind"] in ("call", "tool")]
    token_stages = {}
    for call in calls:
        step = call["step"]
        if not 0 < step <= len(steps):
            continue
        stage_name = STAGE_FOR_STEP.get(steps[step - 1]["label"])
        if stage_name:
            for field in ("input_tokens", "cached_input_tokens", "output_tokens"):
                if field in call:
                    stage = token_stages.setdefault(stage_name, {})
                    stage[field] = stage.get(field, 0) + call[field]
    token_totals = {}
    for field in ("input_tokens", "cached_input_tokens", "output_tokens"):
        values = [call[field] for call in calls if field in call]
        token_totals[field] = sum(values) if values else None
    if any("input_tokens" in call and "cached_input_tokens" not in call for call in calls):
        token_totals["cached_input_tokens"] = None
    token_totals["total_tokens"] = (
        sum(token_totals[field] or 0 for field in ("input_tokens", "output_tokens"))
        if any(token_totals[field] is not None for field in ("input_tokens", "output_tokens")) else None
    )
    dense_scores = [hit["score"] for event in searches if event.get("similarity") == "cosine"
                    for hit in event.get("results", [])]
    answer_scores = [hit["score"] for hit in data.get("semantic_faithfulness", [])]
    query_answer = data.get("query_answer_similarity")
    selected = {row["uid"] for row in data.get("merged", [])}
    used = selected.intersection(data.get("cited", []))
    count_by_status = Counter(call["status"] for call in calls)
    completed_searches = [event for event in searches if event["status"] == "complete"]
    processing = [stage["seconds"] for stage in stages if stage["name"] in ("Plan", "Rank", "Analyze")
                  and stage["seconds"] is not None]
    metrics = {
        "searches": len(searches) if recorded else None,
        "calls": len(calls) if recorded else None,
        "succeeded": count_by_status["complete"] if recorded else None,
        "failed": count_by_status["failed"] if recorded else None,
        "retries": None,
        **token_totals,
        "token_calls": sum("input_tokens" in call or "output_tokens" in call for call in calls),
        "seconds": elapsed,
        "search_seconds": data.get("retrieval_seconds") if recorded else next(
            (step["seconds"] for step in steps if step["label"] == "BM25 database search"), None),
        "processing_seconds": round(sum(processing), 3) if processing else None,
        "generation_seconds": next((step["seconds"] for step in steps
                                    if step["label"] in ("Write answer", "LLM rewrite", "Direct answer")), None),
        "retrieved": sum(event.get("returned", 0) for event in completed_searches)
                     if recorded and searches else None,
        "filtered": sum(event["candidates"] - event["matched"] for event in completed_searches
                        if "candidates" in event and "matched" in event)
                    if any("matched" in event for event in completed_searches) else None,
        "selected": len(selected) if "merged" in data else None,
        "after_filter": data.get("after_filter"),
        "used": len(used) if ("cited" in data or data.get("result") == "no hits") and "merged" in data else None,
        "providers": sorted({event["provider"] for event in searches if "provider" in event}),
        "search_types": dict(Counter(event["name"] for event in searches)),
        "token_stages": token_stages,
        "similarity": {"query_result": dense_scores, "answer_result": answer_scores,
                       "query_answer": [query_answer] if query_answer is not None else []},
        "plan_steps": sum(stage["planned"] for stage in stages) if steps else None,
        "plan_completed": sum(stage["status"] == "complete" for stage in stages) if steps else None,
    }
    return {"query": query, "status": status, "error": error, "stages": stages,
            "operations": operations, "metrics": metrics, "plan": data.get("plan"),
            "filter_audit": data.get("filter_audit"),
            "cited_filter_audit": data.get("cited_filter_audit"),
            "selected": data.get("merged", []), "cited": sorted(used),
            "semantic_scores": data.get("semantic_faithfulness", []),
            "semantic_model": data.get("semantic_model"), "recording": not recorded}


def save_execution(identifier, execution):
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "id": identifier, "query": execution["query"], "status": execution["status"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "metrics": execution["metrics"],
    }
    with closing(sqlite3.connect(DATABASE)) as database, database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS executions (
                id TEXT PRIMARY KEY, summary TEXT NOT NULL, detail TEXT NOT NULL
            )
        """)
        database.execute("INSERT INTO executions VALUES (?, ?, ?)",
                         (identifier, json.dumps(row), json.dumps(execution)))


def load_execution(identifier):
    if not DATABASE.is_file():
        return None
    with closing(sqlite3.connect(DATABASE)) as database:
        row = database.execute("SELECT detail FROM executions WHERE id = ?", (identifier,)).fetchone()
    return json.loads(row[0]) if row else None


def dashboard():
    """Aggregate summaries without loading result content or full execution traces."""
    totals, counts, searches, statuses = Counter(), Counter(), Counter(), Counter()
    providers = set()
    stage_tokens = {}
    recent = []
    similarity = {key: {"count": 0, "sum": 0.0, "bins": [0] * 10} for key in SIMILARITIES}
    if DATABASE.is_file():
        with closing(sqlite3.connect(DATABASE)) as database:
            for (encoded,) in database.execute("SELECT summary FROM executions ORDER BY rowid DESC"):
                row = json.loads(encoded)
                metrics = row["metrics"]
                statuses[row["status"]] += 1
                providers.update(metrics["providers"])
                searches.update(metrics["search_types"])
                for stage, usage in metrics.get("token_stages", {}).items():
                    stage_tokens.setdefault(stage, Counter()).update(usage)
                for key, value in metrics.items():
                    if isinstance(value, (int, float)):
                        totals[key] += value
                        counts[key] += 1
                for key, scores in metrics["similarity"].items():
                    series = similarity[key]
                    for value in scores:
                        series["count"] += 1
                        series["sum"] += value
                        series["bins"][min(9, max(0, int((value + 1) * 5)))] += 1
                if len(recent) < 40:
                    row["metrics"]["similarity"] = {
                        key: sum(scores) / len(scores) if scores else None
                        for key, scores in metrics["similarity"].items()
                    }
                    recent.append(row)
    for series in similarity.values():
        total = series.pop("sum")
        series["mean"] = total / series["count"] if series["count"] else None
    return {"total": sum(statuses.values()), "statuses": statuses, "totals": totals,
            "counts": counts, "search_types": searches, "providers": sorted(providers),
            "similarity": similarity, "token_stages": stage_tokens, "recent": recent}
