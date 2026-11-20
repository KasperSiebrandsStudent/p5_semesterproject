"""The router evaluations for the Evaluation view (ui/static/dashboard.js).

python -m finetune.evaluate and python -m finetune.benchmark write JSON reports
to finetune/output/. The chat in Docker has no finetune/output, so a report
can also be copied to eval/results/router/ to show it there.
"""

import json
from datetime import datetime, timezone

from config import project_path

FOLDERS = ("finetune/output", "eval/results/router")


def _report(name, result, file, split=None):
    return {
        "name": name,
        "model": result.get("model", name),
        "split": result.get("split", split),
        "scores": result.get("scores", {}),
        "run_id": result.get("run_id"),
        "manifest": result.get("manifest"),
        "audit": result.get("audit"),
        "records": result.get("records", []),
        "confusion": result.get("confusion"),
        "seconds": result.get("seconds"),
        "file": file.name,
        "modified": datetime.fromtimestamp(file.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
    }


def router_reports():
    """Every saved router evaluation, newest first; a benchmark gives two (base and fine-tuned)."""
    reports = []
    for folder in FOLDERS:
        directory = project_path(folder)
        if not directory.is_dir():
            continue
        for file in sorted(directory.glob("eval_*.json")) + sorted(directory.glob("benchmark_*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if file.name.startswith("benchmark_"):
                for role, result in (data.get("results") or {}).items():
                    reports.append(_report(f"{result.get('model', role)} ({role}, benchmark)", result, file,
                                           data.get("split")))
            elif isinstance(data.get("scores"), dict):
                reports.append(_report(data.get("model", file.stem), data, file))
    return sorted(reports, key=lambda report: report["modified"], reverse=True)
