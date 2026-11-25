"""The benchmark page's API (/grade): start a suite run, grade it, make the final results.

    GET  /api/suites                          every suite run with its progress, the graders, whether one runs,
                                              and the experiments (tag, reason, metrics) to choose from
    POST /api/suites/start                    start a run: {"experiments": ["dm2", "rt1"] | null (all), "limit": 3 | null}
    POST /api/suites/<run>/stop               stop a running run
    GET  /api/suites/<run>/work?grader=Peter  that grader's answers and pools, and their grades so far
    GET  /api/suites/<run>/grading            per grader: assigned and graded; agreement so far
    POST /api/suites/<run>/answer             {"grader", "key", "grade": {"criteria", "failure", "note"}}
    POST /api/suites/<run>/pool               {"grader", "question", "programmes": {uid: grade}}
    POST /api/suites/<run>/final              compute the final results (eval/benchmark/final.py)
    GET  /api/suites/<run>/final              the final results
    GET  /api/suites/<run>/heatmap/<name>.svg a heatmap of the final results

The run itself is a separate process (python -m eval.benchmark.suite), so the
chat server keeps answering while it runs and a run survives a page reload.
"""

import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

from config import ROOT

HEATMAP = re.compile(r"[\w.-]{1,80}\.svg")
PROCESSES = {}  # run name -> the process, so a finished one is reaped and not seen as running


def _running():
    """The suite run that is running now, or None."""
    from eval.benchmark import grading
    for process in PROCESSES.values():
        process.poll()  # collects a process that has ended
    for suite in grading.suites():
        if suite["progress"].get("status") in ("starting", "running"):
            return suite
    return None


def start(payload):
    from eval.benchmark import grading
    from eval.benchmark.freeze import lock_holder
    from eval.benchmark.suite import new_name, plan
    from eval.benchmark import daily_cases
    from eval.benchmark.suite import SETTINGS

    if _running() or lock_holder():
        return 409, {"error": "A run is already going. Wait for it, or stop it first."}
    daily_cases.ensure_template(SETTINGS["benchmark"]["cases"])
    limit = payload.get("limit")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
        return 400, {"error": "The question limit must be a positive whole number."}
    selected = payload.get("experiments")
    if selected is not None:
        if not isinstance(selected, list) or not selected or not all(isinstance(tag, str) for tag in selected):
            return 400, {"error": "Choose at least one experiment."}
        plan(selected=selected)  # an unknown tag raises ValueError: 400
    name = new_name(quick=bool(limit))
    folder = grading.results_folder() / name
    folder.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "eval.benchmark.suite", "--name", name]
    if limit:
        command += ["--limit", str(limit)]
    if selected is not None:
        command += ["--experiments", ",".join(selected)]
    log = (folder / "log.txt").open("w", encoding="utf-8")
    process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                               start_new_session=True)
    PROCESSES[name] = process
    # until the run writes its own progress, the page sees that it is starting
    (folder / "progress.json").write_text(json.dumps({
        "name": name, "status": "starting", "pid": process.pid, "started_at": None, "total_runs": None,
        "done_runs": 0, "phases": [], "current": "Starting", "error": None,
        "experiments": selected or plan()["selected"]}), encoding="utf-8")
    return 202, {"name": name}


def stop(folder):
    progress_path = Path(folder) / "progress.json"
    progress = json.loads(progress_path.read_text(encoding="utf-8"))
    if progress.get("status") not in ("starting", "running"):
        return 409, {"error": "This run is not running."}
    try:
        os.killpg(int(progress["pid"]), signal.SIGTERM)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    progress.update(status="stopped", current=None, error="Stopped on the benchmark page.")
    progress_path.write_text(json.dumps(progress, indent=2), encoding="utf-8")
    return 200, {"stopped": Path(folder).name}


def get(path, query):
    """(status, body, content type) for a GET under /api/suites."""
    from eval.benchmark import experiments, final, grading
    from eval.benchmark.suite import SETTINGS, SUITE

    parts = path.strip("/").split("/")[2:]  # after api/suites
    try:
        if not parts:
            return 200, {"suites": grading.suites(), "graders": grading.graders(),
                         "running": (_running() or {}).get("name"),
                         "experiments": experiments.catalogue(SUITE, SETTINGS["benchmark"]["setups"]),
                         "groups": experiments.GROUPS, "kinds": experiments.KINDS,
                         "cross_cutting": experiments.CROSS_CUTTING}, None
        folder = grading.suite_folder(parts[0])
        if parts[1:] == ["work"]:
            return 200, grading.work(folder, (query.get("grader") or [""])[0]), None
        if parts[1:] == ["grading"]:
            return 200, grading.grading_progress(folder), None
        if parts[1:] == ["final"]:
            path = final.final_folder(folder.name) / "final.json"
            if not path.is_file():
                return 404, {"error": "No final results yet."}, None
            return 200, path.read_bytes(), "application/json; charset=utf-8"
        if len(parts) == 3 and parts[1] == "heatmap" and HEATMAP.fullmatch(parts[2]):
            path = final.final_folder(folder.name) / "heatmaps" / parts[2]
            if path.is_file():
                return 200, path.read_bytes(), "image/svg+xml"
    except ValueError as error:
        return 400, {"error": str(error)}, None
    return 404, {"error": "Page not found"}, None


def post(path, payload):
    """(status, body) for a POST under /api/suites."""
    from eval.benchmark import final, grading

    parts = path.strip("/").split("/")[2:]
    try:
        if parts == ["start"]:
            return start(payload)
        if len(parts) != 2:
            return 404, {"error": "Unknown action"}
        folder = grading.suite_folder(parts[0])
        if parts[1] == "stop":
            return stop(folder)
        if parts[1] == "answer":
            return 200, grading.save_answer(folder, payload.get("grader"), payload.get("key"), payload.get("grade"))
        if parts[1] == "pool":
            return 200, grading.save_pool(folder, payload.get("grader"), payload.get("question"),
                                          payload.get("programmes"))
        if parts[1] == "final":
            final.make_final(folder.name)
            return 200, json.loads((final.final_folder(folder.name) / "final.json").read_text(encoding="utf-8"))
    except ValueError as error:
        return 400, {"error": str(error)}
    return 404, {"error": "Unknown action"}
