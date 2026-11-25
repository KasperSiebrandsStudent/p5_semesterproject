"""Where a benchmark run keeps its output, and which version it is.

Every run of the suite (suite.py) gets a version: v001, v002, ... in the order
they were started, and one folder that holds everything about it:

    eval/benchmark_runs/
      index.json                      every run: version, date, status, questions, experiments, commit
      v003_20261125-1004/             version 3, started 25 Nov 2026 10:04 (UTC); "_quick" for a quick try
        manifest.json                 what ran: questions (file, version, sha256), ticked experiments,
                                      pipelines and models, settings, git commit, freeze record
        progress.json                 what is running now and every phase (not committed)
        log.txt                       what the run printed (not committed)
        raw/                          the automatic output
          answers.jsonl               every answer the moment it is scored: kept when a run stops early
          results.json                every question of every pipeline, with all scores and timings
          runs.csv                    the same, one row per question and pipeline
          finetune/                   dm1: FunctionGemma before and after fine-tuning
        grades/                       the hand grades, one file per grader (jonas.json, peter.json ...)
        final/                        for the report, made after grading (final.py)
          final.json  summary.md  tables/*.csv  heatmaps/*.svg

A version is never reused or overwritten: a new run is a new folder. The final
results can be made again inside a run (after more grading); they replace that
run's final/ only. Everything but progress.json and log.txt is committed, so
the team shares the runs, the grades and the results through git.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from config import load_yaml, project_path

SETTINGS = load_yaml("eval.yaml")
RUN_NAME = re.compile(r"v(\d{3,})_[\w.-]{1,60}")


def runs_folder():
    return project_path(SETTINGS["benchmark"].get("runs_dir", "eval/benchmark_runs"))


def run_folder(name, folder=None):
    """The folder of that run, or ValueError. Only plain run names in the runs folder."""
    if not isinstance(name, str) or not RUN_NAME.fullmatch(name):
        raise ValueError("Unknown run.")
    path = Path(folder or runs_folder()) / name
    if not ((path / "progress.json").is_file() or (path / "manifest.json").is_file()):
        raise ValueError("Unknown run.")
    return path


# the parts of a run folder
def raw_folder(run):
    return Path(run) / "raw"


def results_path(run):
    return raw_folder(run) / "results.json"


def answers_path(run):
    """One JSON line per scored answer, written as the run goes (a stopped run keeps them)."""
    return raw_folder(run) / "answers.jsonl"


def append_answer(run, answer):
    path = answers_path(run)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(answer, ensure_ascii=False, default=str) + "\n")
        stream.flush()


# what the page writes into a run's folder before the run itself starts
STARTING_FILES = {"progress.json", "log.txt"}


def fresh(run):
    """True when the folder is new or only has what the page wrote before starting it: never reuse a run."""
    run = Path(run)
    return not run.exists() or all(path.name in STARTING_FILES for path in run.iterdir())


def grades_folder(run):
    return Path(run) / "grades"


def final_folder(run):
    return Path(run) / "final"


def version_of(name):
    match = RUN_NAME.fullmatch(str(name))
    return int(match.group(1)) if match else None


def next_name(folder=None, quick=False):
    """The next version's folder name: v004_20261125-1004 (UTC), with _quick for a quick try."""
    folder = Path(folder or runs_folder())
    taken = [version_of(path.name) for path in folder.glob("v*_*")] if folder.is_dir() else []
    number = max([v for v in taken if v is not None], default=0) + 1
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    return f"v{number:03d}_{stamp}" + ("_quick" if quick else "")


def cases_version(path):
    """The version written in a question file's name: catalogue_bilingual_100_v2.csv -> "v2"."""
    match = re.search(r"_(v\d+)$", Path(path).stem)
    return match.group(1) if match else None


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    temporary.replace(path)  # nobody reads half a file


def write_manifest(run, **updates):
    """Add to the run's manifest.json (created on the first call)."""
    path = Path(run) / "manifest.json"
    manifest = read_json(path) or {"version": version_of(Path(run).name), "name": Path(run).name}
    manifest.update(updates)
    write_json(path, manifest)
    return manifest


def update_index(folder=None):
    """Write index.json: one line per run, newest last, for finding a version without opening folders."""
    folder = Path(folder or runs_folder())
    entries = []
    for run in sorted(folder.glob("v*_*"), key=lambda path: version_of(path.name) or 0):
        if not run.is_dir() or version_of(run.name) is None:
            continue
        manifest = read_json(run / "manifest.json") or {}
        progress = read_json(run / "progress.json") or {}
        entries.append({
            "version": version_of(run.name), "name": run.name,
            "created": manifest.get("created") or progress.get("started_at"),
            "status": manifest.get("status") or progress.get("status"),
            "questions": manifest.get("cases"), "experiments": manifest.get("experiments"),
            "limit": manifest.get("limit"), "git_commit": manifest.get("git_commit"),
            "graders": sorted(path.stem for path in grades_folder(run).glob("*.json")),
            "final": (final_folder(run) / "final.json").is_file(),
        })
    write_json(folder / "index.json", {"runs": entries})
    return entries
