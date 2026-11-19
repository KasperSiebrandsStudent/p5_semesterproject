"""Persistent, human-judged retrieval evaluations for the dashboard."""

import json
import threading
from datetime import datetime, timezone

from config import load_yaml, project_path
from eval.metrics import aggregate_evaluations, evaluate_rankings

_CONFIG = load_yaml("eval.yaml")
_RESULTS_PATH = project_path(_CONFIG.get("dashboard_results", "eval/results/retrieval_evaluations.json"))
_LOCK = threading.Lock()


def load_evaluations():
    if not _RESULTS_PATH.exists():
        return []
    try:
        data = json.loads(_RESULTS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_evaluation(query, source, rankings, judgments, metrics, execution_id=None):
    row = {
        "query": query,
        "source": source,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rankings": rankings,
        "judgments": judgments,
        "metrics": metrics,
        "execution_id": execution_id,
    }
    with _LOCK:
        rows = load_evaluations()
        rows.append(row)
        _RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = _RESULTS_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(_RESULTS_PATH)
    return row


def _with_current_metrics(row):
    """Recompute the metrics from the stored rankings and grades.

    Rows saved before a metric was added then get it too, so every mean on the
    dashboard covers all judged queries.
    """
    rankings, judgments = row.get("rankings"), row.get("judgments")
    if not isinstance(rankings, dict) or not isinstance(judgments, dict):
        return row
    try:
        metrics = evaluate_rankings(rankings, judgments, k=int(_CONFIG.get("dcg_k", 10)))
    except (TypeError, ValueError):
        return row
    return dict(row, metrics=metrics)


def dashboard_data():
    rows = [_with_current_metrics(row) for row in load_evaluations()]
    return {
        "count": len(rows),
        "metrics": aggregate_evaluations(rows),
        "evaluations": [
            {"query": row.get("query", ""), "source": row.get("source"),
             "created_at": row.get("created_at"), "metrics": row.get("metrics", {}),
             "execution_id": row.get("execution_id")}
            for row in reversed(rows)
        ],
    }
