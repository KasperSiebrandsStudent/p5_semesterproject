"""Write the results of a benchmark, with everything needed to reproduce them.

Two files per run, in eval/results/ (or --output):

    benchmark_<time>.json   meta, summary, broadcasters, comparisons and every run
    benchmark_<time>.csv    one row per run, for a spreadsheet; its human_label and
                            failure_category columns are empty for the team to fill
                            in, then read with python -m eval.benchmark.labels
"""

import csv
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from config import ROOT, load_yaml, project_path


def git_commit():
    """The commit the code ran at; "+changes" when the working tree had uncommitted edits."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    try:
        return git("rev-parse", "--short", "HEAD") + ("+changes" if git("status", "--porcelain") else "")
    except (OSError, subprocess.CalledProcessError):
        revision = os.environ.get("EBU_GIT_COMMIT", "")
        return revision if re.fullmatch(r"[0-9a-f]{7,40}", revision) else None


def catalogue_snapshot(search):
    """What the catalogues looked like: they change every day, so a result without this cannot be repeated."""
    database = project_path(load_yaml("psm.yaml").get("database", "data/qdrant"))
    stamp = max((path.stat().st_mtime for path in Path(database).rglob("*") if path.is_file()), default=None)
    return {
        "programmes": {name: len(index.movies) for name, index in (getattr(search, "indexes", None) or {}).items()},
        "database": str(database.relative_to(ROOT)) if database.is_relative_to(ROOT) else str(database),
        "database_modified": datetime.fromtimestamp(stamp, timezone.utc).isoformat(timespec="seconds") if stamp else None,
    }


def meta(args, cases_hash, variants, search, created):
    llm = load_yaml("llm.yaml")
    fusion = load_yaml("fusion.yaml")
    return {
        "created": created,
        "git_commit": git_commit(),
        "cases": {"file": str(args.cases), "sha256": cases_hash, "questions": args.questions},
        "repeats": args.repeats,
        "variants": variants,
        "catalogue": catalogue_snapshot(search),
        "settings": {
            "answer_temperature": llm["request"].get("temperature"),
            "router_temperature": 0,
            "rrf_k": fusion.get("rrf_k"),
            "mode_weights": fusion.get("mode_weights"),
            "embedding_model": load_yaml("dense.yaml").get("model"),
            "ranking_depth": load_yaml("eval.yaml").get("dcg_k"),
        },
    }


# the columns the team fills in after a run; kept first so they are easy to find
HAND_COLUMNS = ("human_label", "faithfulness_label", "faithfulness_notes", "failure_category")


def flat(run):
    """One run as a CSV row: lists and dicts become JSON text."""
    return {key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
            for key, value in run.items()}


def write(folder, report):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = report["meta"]["created"].replace(":", "").replace("-", "")[:15]
    path = folder / f"benchmark_{stamp}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    table = write_csv(path.with_suffix(".csv"), report["runs"])
    return path, table


def write_csv(table, runs):
    """One row per run; lists and dicts as JSON text."""
    rows = [flat(run) for run in runs]
    first = ["variant", "id", "repeat", "question", "answer", *HAND_COLUMNS]
    columns = list(dict.fromkeys(first + [key for row in rows for key in row]))
    with Path(table).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    return table


def created_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
