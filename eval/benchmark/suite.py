"""Every automatic experiment in one run: the benchmark suite.

    python -m eval.benchmark.suite                       # every experiment of config/eval.yaml
    python -m eval.benchmark.suite --experiments dm2,rt1 # only these
    python -m eval.benchmark.suite --limit 3             # a quick try on the first 3 questions
    python -m eval.benchmark.suite --plan                # which pipelines would run

The benchmark page (/grade) starts the same command with the experiments ticked there.

Each experiment has a tag and changes one thing of the base setup (config/eval.yaml,
benchmark.suite.experiments; the reasons and metrics are in experiments.py):

    dm1  FunctionGemma before and after fine-tuning (its own test set, finetune/benchmark.py)
    dm2  router: fine-tuned FunctionGemma, gpt-oss:20b, Gemma 4 E4B (gpt-oss always answers)
    dm3  keyword rules after the router off / on
    rt1  keyword search, meaning search, both
    rt2  programmes per search and broadcaster
    rt3  programmes given to the answer after the fusion
    rt4  one metadata field at a time left out of the keyword search
    gn1  one group of metadata at a time left out of what the answer model gets
    pl1  fine-tuned FunctionGemma + gpt-oss:20b, the chat (whole pipeline, graded by hand)
    pl2  fine-tuned FunctionGemma + Gemma 4 E4B
    pl3  gpt-oss:20b routes and answers
    pl4  Gemma 4 E4B routes and answers
         the pl pipelines are compared together in the final results

A pipeline that several experiments share (the base setup is in all of them)
runs once.

The catalogue, the programme guide and the clock are frozen for the whole run
(freeze.py). Everything goes to eval/results/suite_<time>/:

    progress.json   what is running now, and when every phase started and ended (the page reads it)
    results.json    meta (settings, freeze, commit), phases, every experiment's summary and
                    comparisons, broadcasters, the fine-tuning table and every run
    runs.csv        one row per run
    log.txt         what the run printed (when started from the page)

Grading by hand (grading.py) and the final results (final.py) work on this folder.
"""

import argparse
import json
import os
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import load_yaml, project_path
from eval.benchmark import cases as case_file
from eval.benchmark import report, setups, summary
from eval.benchmark.experiments import EXPERIMENTS
from eval.benchmark.freeze import frozen

SETTINGS = load_yaml("eval.yaml")
SUITE = SETTINGS["benchmark"]["suite"]
RULES = {"off": False, "on": True, False: False, True: True}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def suites_folder():
    return project_path(SETTINGS["results_dir"])


# ---------------------------------------------------------------------------
# The plan: which pipelines each experiment runs
# ---------------------------------------------------------------------------

def tags(config=None):
    return list((config or SUITE)["experiments"])


def plan(config=None, selected=None):
    """Which pipelines the selected experiments run (every experiment when selected is None).

    {"experiments": {tag: [variant names]}, "variants": [every pipeline once],
     "finetune": {"tag", "split"} or None, "graded_experiments": [ticked tags graded by hand], "selected": [tags]}
    """
    config = config or SUITE
    base = config["base_setup"]
    selected = list(selected) if selected else tags(config)
    unknown = set(selected) - set(tags(config))
    if unknown:
        raise ValueError(f"unknown experiments {sorted(unknown)}; config/eval.yaml has {tags(config)}")
    experiments, variants, finetune = {}, {}, None
    for name, options in config["experiments"].items():
        options = options or {}
        if name not in selected:
            continue
        if "finetune" in options:  # not a pipeline: the router alone on its own test set
            finetune = {"tag": name, "split": options["finetune"]}
            continue
        listed = setups.variants(
            options.get("setups") or [base],
            retrievers=options.get("retrievers") or ["hybrid"],
            search_limits=options.get("search_limits") or [None],
            final_limits=options.get("final_limits") or [None],
            rules=[RULES[value] for value in options.get("rules") or ["off"]],
            bm25_drops=[None if value == "none" else value for value in options.get("bm25_drops") or ["none"]],
            context_drops=[None if value == "none" else value for value in options.get("context_drops") or ["none"]],
        )
        experiments[name] = [variant["name"] for variant in listed]
        for variant in listed:
            variants.setdefault(variant["name"], variant)
    graded = [tag for tag in config.get("graded_experiments") or [] if tag in experiments]  # ticked ones only
    return {"experiments": experiments, "variants": list(variants.values()), "finetune": finetune,
            "graded_experiments": graded,
            "selected": [tag for tag in tags(config) if tag in selected]}


# ---------------------------------------------------------------------------
# Progress, for the page: written after every question
# ---------------------------------------------------------------------------

class Progress:
    """progress.json of a run: status, counts, the current phase and every phase's start and end."""

    def __init__(self, folder, name, total):
        self.path = Path(folder) / "progress.json"
        self.data = {"name": name, "status": "running", "pid": os.getpid(), "started_at": now(), "ended_at": None,
                     "total_runs": total, "done_runs": 0, "started_runs": 0, "current": None, "phases": [],
                     "error": None}
        self.write()

    def write(self):
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)  # the page never reads half a file

    @contextmanager
    def phase(self, name, **details):
        """One phase of the run, with when it started and ended."""
        entry = {"phase": name, "started_at": now(), "ended_at": None, "seconds": None, **details}
        self.data["phases"].append(entry)
        self.data["current"] = name
        self.write()
        started = time.perf_counter()
        try:
            yield entry
        finally:
            entry.update(ended_at=now(), seconds=round(time.perf_counter() - started, 3))
            self.write()

    def question(self, experiment):
        """Called before each question; the page shows the experiment, not the pipeline, to keep grading blind."""
        self.data["current"] = f"Experiment: {experiment}"
        self.data["done_runs"] = self.data["started_runs"]
        self.data["started_runs"] += 1
        self.write()

    def finish(self, status, error=None):
        self.data.update(status=status, ended_at=now(), current=None, error=error)
        self.write()


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

def run_suite(name, limit=None, selected=None, folder=None):
    """Run the selected experiments (every one when None); returns the path of results.json."""
    from eval.benchmark.__main__ import load_pipeline, run_all, similarity_of

    folder = Path(folder or suites_folder()) / name
    folder.mkdir(parents=True, exist_ok=True)
    cases_path = SETTINGS["benchmark"]["cases"]
    cases = case_file.read_cases(cases_path)[:limit]
    if not cases:
        raise ValueError(f"{cases_path} has no questions")
    planned = plan(selected=selected)
    titles = {tag: EXPERIMENTS.get(tag, {}).get("title", tag) for tag in planned["selected"]}
    repeats = SUITE.get("repeats", 1)
    progress = Progress(folder, name, len(cases) * len(planned["variants"]) * repeats)
    progress.data["experiments"] = planned["selected"]
    experiment_of = {}
    for experiment, names in planned["experiments"].items():
        for variant in names:
            experiment_of.setdefault(variant, experiment)

    try:
        with progress.phase("Load the pipeline"):
            search = load_pipeline()
            encoder = None
            if any(case["expected_answer"] for case in cases):
                from retrieval.dense import DEFAULT_MODEL, OllamaEncoder
                encoder = OllamaEncoder(DEFAULT_MODEL)

        runs, graphs, routers = [], {}, setups.Routers()
        with frozen(search, name) as freeze:
            for experiment, names in planned["experiments"].items():
                todo = [v for v in planned["variants"] if v["name"] in names and experiment_of[v["name"]] == experiment]
                if not todo:
                    continue  # all its pipelines already ran in an earlier experiment
                with progress.phase(f"{experiment}: {titles[experiment]}", experiment=experiment,
                                    pipelines=len(todo)):
                    for number, variant in enumerate(todo, start=1):
                        with progress.phase(f"Pipeline {number} of {len(todo)}", experiment=experiment,
                                            variant=variant["name"]):
                            runs += run_all(cases, [variant], search, routers, repeats, similarity_of(encoder),
                                            progress=lambda *_, e=experiment: (progress.question(e)),
                                            graphs=graphs)
                            progress.data["done_runs"] = len(runs)
                            progress.write()

        for run in runs:
            run["experiments"] = [e for e, names in planned["experiments"].items() if run["variant"] in names]

        finetune = None
        if planned["finetune"]:
            tag = planned["finetune"]["tag"]
            with progress.phase(f"{tag}: {titles[tag]}", experiment=tag):
                try:
                    from finetune.benchmark import compare
                    finetune = compare(planned["finetune"]["split"], limit=limit,
                                       output=str(folder / "finetune"))
                    finetune["tag"] = tag
                except Exception as error:  # the experiments are still worth keeping
                    finetune = {"tag": tag, "error": repr(error)}

        with progress.phase("Summaries"):
            samples = SETTINGS["benchmark"]["bootstrap_samples"]
            experiments = {}
            for experiment, names in planned["experiments"].items():
                members = [run for run in runs if run["variant"] in names]
                experiments[experiment] = {"variants": names, "summary": summary.summarize(members, samples),
                                           "comparisons": summary.compare(members)}
            results = {
                "meta": {
                    "name": name, "created": progress.data["started_at"], "git_commit": report.git_commit(),
                    "cases": {"file": cases_path, "sha256": case_file.file_hash(cases_path), "questions": len(cases)},
                    "repeats": repeats, "plan": planned, "suite": SUITE, "freeze": freeze,
                    "catalogue": report.catalogue_snapshot(search),
                },
                "phases": progress.data["phases"],
                "experiments": experiments,
                **summary.broadcasters(runs),
                "finetune": finetune,
                "runs": runs,
            }
            path = folder / "results.json"
            path.write_text(json.dumps(results, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
            report.write_csv(folder / "runs.csv", runs)
        progress.finish("done")
        return path
    except Exception as error:
        progress.finish("failed", f"{error!r}\n{traceback.format_exc(limit=6)}")
        raise


def titles_of(tag):
    return EXPERIMENTS.get(tag, {}).get("title", "")


def new_name():
    return "suite_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")


def main():
    parser = argparse.ArgumentParser(prog="python -m eval.benchmark.suite", description=__doc__.splitlines()[0])
    parser.add_argument("--name", help="folder name in eval/results (default: suite_<time>)")
    parser.add_argument("--limit", type=int, help="only the first N questions (a quick try)")
    parser.add_argument("--experiments", help=f"comma-separated tags (default: all of {','.join(tags())})")
    parser.add_argument("--plan", action="store_true", help="print which pipelines would run, and stop")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    selected = [tag.strip() for tag in args.experiments.split(",") if tag.strip()] if args.experiments else None
    try:
        planned = plan(selected=selected)
    except ValueError as error:
        parser.error(str(error))
    if args.plan:
        for experiment, names in planned["experiments"].items():
            print(f"{experiment} {titles_of(experiment)}: {', '.join(names)}")
        if planned["finetune"]:
            print(f"{planned['finetune']['tag']} {titles_of(planned['finetune']['tag'])}: "
                  f"router test set ({planned['finetune']['split']})")
        print(f"{len(planned['variants'])} pipelines")
        return
    path = run_suite(args.name or new_name(), args.limit, selected)
    print(f"\nResults: {path}")


if __name__ == "__main__":
    main()
