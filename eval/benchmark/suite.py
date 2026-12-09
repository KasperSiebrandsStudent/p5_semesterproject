"""Every automatic experiment in one run: the benchmark suite.

    python -m eval.benchmark.suite                       # every experiment of config/eval.yaml
    python -m eval.benchmark.suite --experiments dm2,rt1 # only these
    python -m eval.benchmark.suite --limit 3             # a quick try on the first 3 questions
    python -m eval.benchmark.suite --plan                # which pipelines would run

The benchmark page (/grade) starts the same command with the experiments ticked there.

Each experiment has a tag and changes one thing of the base setup (config/eval.yaml,
benchmark.suite.experiments; the reasons and metrics are in experiments.py):

    dm1  FunctionGemma before and after fine-tuning (the same catalogue questions as the suite)
    dm2  router: fine-tuned FunctionGemma, gpt-oss:20b, Gemma 4 E4B (gpt-oss always answers)
    dm3  keyword rules after the router off / on
    rt1  keyword search, meaning search, both
    rt2  programmes per search and broadcaster
    rt3  programmes given to the answer after the fusion
    rt4  one metadata field at a time left out of the keyword search
    gn1  one group of metadata at a time left out of what the answer model gets
    pl1  fine-tuned FunctionGemma + gpt-oss:20b, the chat (whole pipeline, graded by hand)
    pl2  fine-tuned FunctionGemma + Gemma 4 E4B
         the pl pipelines are compared together in the final results

A pipeline that several experiments share (the base setup is in all of them)
runs once.

The catalogue, the programme guide and the clock are frozen for the whole run
(freeze.py). Every run is a new version with a folder of its own,
eval/benchmark_runs/v<NNN>_<date>/ (runs.py has the layout):

    manifest.json       what ran: questions and their version, experiments, pipelines, commit, freeze
    progress.json       what is running now, and when every phase started and ended (the page reads it)
    raw/results.json    meta, phases, every experiment's summary and comparisons, broadcasters,
                        the fine-tuning table and every question of every pipeline
    raw/runs.csv        one row per question and pipeline
    log.txt             what the run printed (when started from the page)

Grading by hand (grading.py) adds grades/, the final results (final.py) final/.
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
from eval.benchmark import report, runs as run_files, setups, summary
from eval.benchmark import daily_cases, validation
from eval.benchmark.experiments import EXPERIMENTS
from eval.benchmark.freeze import frozen

SETTINGS = load_yaml("eval.yaml")
SUITE = SETTINGS["benchmark"]["suite"]
RULES = {"off": False, "on": True, False: False, True: True}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def suites_folder():
    return run_files.runs_folder()


# ---------------------------------------------------------------------------
# The plan: which pipelines each experiment runs
# ---------------------------------------------------------------------------

def tags(config=None):
    return list((config or SUITE)["experiments"])


def plan(config=None, selected=None):
    """Which pipelines the selected experiments run (every experiment when selected is None).

    Every pipeline has "answer": False when only experiments marked answer: false
    (config/eval.yaml) run it; it then stops before the answer model (run_all).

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
            variants.setdefault(variant["name"], dict(variant, answer=False))
            # answer: false = the experiment is scored on routing and search only. A pipeline
            # writes answers when any selected experiment that runs it needs them.
            if options.get("answer", True):
                variants[variant["name"]]["answer"] = True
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
        self.data["started_runs"] += 1
        self.write()

    def completed(self, folder, answer):
        run_files.append_answer(folder, answer)
        self.data["done_runs"] += 1
        self.write()

    def finish(self, status, error=None):
        self.data.update(status=status, ended_at=now(), current=None, error=error)
        self.write()


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

def run_suite(name, limit=None, selected=None, folder=None, *, replay=None):
    """Run the selected experiments (every one when None); returns the path of results.json."""
    from eval.benchmark.__main__ import load_pipeline, run_all, similarity_of

    if not run_files.RUN_NAME.fullmatch(name):
        raise ValueError(f"{name!r} is not a run name like v004_20261125-1004")
    folder = Path(folder or suites_folder()) / name
    if not run_files.fresh(folder):
        # a run is never overwritten: its answers would no longer match the grades already given
        raise ValueError(f"{folder} already holds a run; start a new version instead")
    folder.mkdir(parents=True, exist_ok=True)
    if replay and limit is not None:
        raise ValueError("A Gemini replay must use all saved baseline questions.")
    if replay:
        cases = replay.cases
        case_info = replay.meta["cases"]
        repeats, suite_settings, planned = replay.repeats, replay.suite, replay.plan
    else:
        cases_path = SETTINGS["benchmark"]["cases"]
        daily_cases.ensure_template(cases_path)
        cases = case_file.read_cases(cases_path)[:limit]
        case_info = {"file": cases_path, "version": run_files.cases_version(cases_path),
                     "sha256": case_file.file_hash(cases_path), "questions": len(cases)}
        repeats, suite_settings, planned = SUITE.get("repeats", 1), SUITE, plan(selected=selected)
    if not cases:
        raise ValueError(f"{case_info['file']} has no questions")
    titles = {tag: EXPERIMENTS.get(tag, {}).get("title", tag) for tag in planned["selected"]}
    provenance = {"gemini_baseline": replay.path.name} if replay else {}
    progress = Progress(folder, name, len(cases) * len(planned["variants"]) * repeats)
    progress.data["experiments"] = planned["selected"]
    run_files.write_manifest(
        folder, created=progress.data["started_at"], status="running", git_commit=report.git_commit(),
        cases=case_info,
        experiments=planned["selected"], limit=limit, repeats=repeats,
        pipelines=planned["variants"], finetune=planned["finetune"], settings=suite_settings, **provenance)
    run_files.update_index(Path(folder).parent)
    experiment_of = {}
    for experiment, names in planned["experiments"].items():
        for variant in names:
            experiment_of.setdefault(variant, experiment)

    try:
        use_daily = not replay and project_path(cases_path) == project_path(daily_cases.TEMPLATE)
        if use_daily:
            with progress.phase("Validate evaluation/training separation"):
                separation = validation.training_overlap(cases)
                run_files.write_json(run_files.raw_folder(folder) / "training_separation.json", separation)
                if any(separation["matches"].values()):
                    raise ValueError(f"Benchmark questions overlap training/validation data: {separation['matches']}")
        with progress.phase("Load the pipeline"):
            search = load_pipeline()
            encoder = None
            if any(case["expected_answer"] for case in cases):
                from retrieval.dense import DEFAULT_MODEL, OllamaEncoder
                encoder = OllamaEncoder(DEFAULT_MODEL)

        runs, graphs, routers = [], {}, setups.Routers()
        guide_path = run_files.raw_folder(folder) / "guides.json" if use_daily and any(
            case["category"] == "live" for case in cases) else None
        freezer = (frozen(search, name, replay=(replay.freeze, replay.guides)) if replay
                   else frozen(search, name, guide_snapshot=guide_path))
        with freezer as freeze:
            if use_daily:
                cases = daily_cases.for_day(cases, datetime.fromisoformat(freeze["frozen_at"]))
                if guide_path:
                    guide_data = json.loads(guide_path.read_text(encoding="utf-8"))
                    cases = daily_cases.match_live_questions(cases, guide_data["guides"])
                    evidence = validation.live_evidence(cases, guide_data["guides"])
                    run_files.write_json(run_files.raw_folder(folder) / "live_evidence.json", evidence)
                    if evidence["missing_positive_cases"]:
                        missing = set(evidence["missing_positive_cases"])
                        for case in cases:
                            if case["id"] in missing:
                                case["notes"] += " No matching airing was verified in the frozen guide."
                        print("No verified live airing in the frozen guide for: "
                              + ", ".join(evidence["missing_positive_cases"]) + ". Continuing with unverified cases.",
                              flush=True)
                missing_titles = validation.missing_title_evidence(cases, search)
                if missing_titles:
                    run_files.write_json(run_files.raw_folder(folder) / "missing_title_evidence.json", missing_titles)
                    for case in cases:
                        evidence = missing_titles.get(case['id'])
                        if evidence and not evidence['verified']:
                            case['expected_no_results'] = None
                            case['notes'] += ' Absence could not be verified in the frozen catalogue; no-results score disabled.'
                run_files.write_json(run_files.raw_folder(folder) / "cases.json", cases)
                separation = validation.training_overlap(cases)
                run_files.write_json(run_files.raw_folder(folder) / "training_separation.json", separation)
                if any(separation["matches"].values()):
                    raise ValueError(f"Benchmark questions overlap training/validation data: {separation['matches']}")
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
                                            graphs=graphs, done=lambda answer: progress.completed(folder, answer),
                                            workers=suite_settings["workers"], require_gpu=True)
                            if replay and any(run.get("error_code") == "gemini_api_error" for run in runs):
                                raise RuntimeError("Gemini API requests failed. See raw/answers.jsonl for details.")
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
                                       output=str(run_files.raw_folder(folder) / "finetune"))
                    finetune["tag"] = tag
                except Exception as error:  # the experiments are still worth keeping
                    finetune = {"tag": tag, "error": repr(error)}

        with progress.phase("Summaries"):
            samples = SETTINGS["benchmark"]["bootstrap_samples"]
            saved_plan = planned
            experiments = {}
            if replay:
                replay.copy_artifacts(folder)
                saved_plan = replay.combined_plan()
                experiments.update(replay.results["experiments"])
                runs = replay.results["runs"] + runs
                finetune = replay.results.get("finetune")
            for experiment in planned["experiments"]:
                names = saved_plan["experiments"][experiment]
                members = [run for run in runs if run["variant"] in names]
                experiments[experiment] = {"variants": names, "summary": summary.summarize(members, samples),
                                           "comparisons": summary.compare(members)}
            results = {
                "meta": {
                    "name": name, "created": progress.data["started_at"], "git_commit": report.git_commit(),
                    "cases": case_info, **provenance,
                    "repeats": repeats, "plan": saved_plan, "suite": suite_settings, "freeze": freeze,
                    "catalogue": report.catalogue_snapshot(search),
                },
                "phases": progress.data["phases"],
                "experiments": experiments,
                **summary.broadcasters(runs),
                "finetune": finetune,
                "runs": runs,
            }
            path = run_files.results_path(folder)
            run_files.write_json(path, results)
            report.write_csv(run_files.raw_folder(folder) / "runs.csv", runs)
        progress.finish("done")
        run_files.write_manifest(folder, status="done", ended=progress.data["ended_at"], freeze=freeze,
                                 experiments=saved_plan["selected"], pipelines=saved_plan["variants"])
        run_files.update_index(Path(folder).parent)
        return path
    except Exception as error:
        progress.finish("failed", f"{error!r}\n{traceback.format_exc(limit=6)}")
        run_files.write_manifest(folder, status="failed", ended=progress.data["ended_at"], error=repr(error),
                                 note="the answers scored before it stopped are in raw/answers.jsonl")
        run_files.update_index(Path(folder).parent)
        raise


def titles_of(tag):
    return EXPERIMENTS.get(tag, {}).get("title", "")


def new_name(quick=False):
    """The next version's folder name (runs.py)."""
    return run_files.next_name(quick=quick)


def main():
    parser = argparse.ArgumentParser(prog="python -m eval.benchmark.suite", description=__doc__.splitlines()[0])
    parser.add_argument("--name", help="folder name in eval/benchmark_runs (default: the next version, v<NNN>_<date>)")
    parser.add_argument("--limit", type=int, help="only the first N questions (a quick try)")
    parser.add_argument("--experiments", help=f"comma-separated tags (default: all of {','.join(tags())})")
    parser.add_argument("--gemini-against", metavar="RUN_FOLDER",
                        help="add Gemini to a completed suite's dm2 router comparison using its saved data")
    parser.add_argument("--plan", action="store_true", help="print which pipelines would run, and stop")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if args.gemini_against and args.limit is not None:
        parser.error("--gemini-against uses the full set of saved baseline questions")
    selected = [tag.strip() for tag in args.experiments.split(",") if tag.strip()] if args.experiments else None
    if args.name and (not run_files.RUN_NAME.fullmatch(args.name)
                      or not run_files.fresh(run_files.runs_folder() / args.name)):
        parser.error(f"--name must be a new run name like v004_20261125-1004; {args.name!r} is not, or already exists")
    try:
        replay = None
        if args.gemini_against:
            from eval.benchmark.gemini_replay import GeminiReplay
            replay = GeminiReplay(args.gemini_against, selected)
        planned = replay.plan if replay else plan(selected=selected)
    except (ValueError, KeyError) as error:
        parser.error(str(error))
    if args.plan:
        for experiment, names in planned["experiments"].items():
            print(f"{experiment} {titles_of(experiment)}: {', '.join(names)}")
        if planned["finetune"]:
            print(f"{planned['finetune']['tag']} {titles_of(planned['finetune']['tag'])}: "
                  f"router test set ({planned['finetune']['split']})")
        silent = [variant["name"] for variant in planned["variants"] if not variant["answer"]]
        print(f"{len(planned['variants'])} pipelines, {len(planned['variants']) - len(silent)} with answers")
        if silent:
            print(f"routing and search only (no answer model): {', '.join(silent)}")
        return
    path = run_suite(args.name or new_name(quick=args.limit is not None), args.limit, selected, replay=replay)
    print(f"\nResults: {path}")


if __name__ == "__main__":
    main()
