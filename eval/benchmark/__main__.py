"""The command line: python -m eval.benchmark [options]. See eval/benchmark/README.md.

Each list option takes comma-separated values, and every combination is run:

    --setups default,gpt_oss,small      pipelines from config/eval.yaml (router + answer model)
    --retrievers hybrid,bm25,dense      the ablation of the two searches
    --search-limits 5,10,20             programmes per search and broadcaster
    --final-limits 5,10,20              programmes given to the answer after the fusion
    --rules off,on                      the keyword rules after the router
    --bm25-drops none,title,description metadata fields the keyword search ignores
    --context-drops none,description    metadata groups the answer model does not get
    --repeats 3                         run everything this many times (steadier times)
    --no-answer                         routing and search only: no answer model (see run_all)
"""

import argparse
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

from config import load_yaml, project_path
from eval.benchmark import cases as case_file
from eval.benchmark import report, setups, summary
from eval.benchmark.run import observe
from eval.benchmark.scores import score
from models.ollama_gpu import OllamaGpuError, check_gpu

SETTINGS = load_yaml("eval.yaml")


def words(text):
    return [item.strip() for item in text.split(",") if item.strip()]


def optional(text):
    """"none,title" -> [None, "title"]; empty -> [None]."""
    return [None if item == "none" else item for item in words(text)] or [None]


def numbers(text):
    return [int(item) for item in words(text)] if text else [None]


def arguments():
    parser = argparse.ArgumentParser(
        prog="python -m eval.benchmark",
        description="Run a CSV of questions through the chat pipeline and score them. "
                    "List options take comma-separated values; every combination is run. "
                    "See eval/benchmark/README.md.")
    parser.add_argument("--cases", default=SETTINGS["benchmark"]["cases"], help="the CSV of questions (%(default)s)")
    parser.add_argument("--setups", default="default", help="pipelines from config/eval.yaml (%(default)s)")
    parser.add_argument("--retrievers", default="hybrid", help="hybrid, bm25 and/or dense (%(default)s)")
    parser.add_argument("--search-limits", default="", help="e.g. 5,10,20 (default: the chat's own)")
    parser.add_argument("--final-limits", default="", help="e.g. 5,10,20 (default: the chat's own)")
    parser.add_argument("--bm25-drops", default="", help="BM25 fields to switch off one at a time, e.g. none,title")
    parser.add_argument("--context-drops", default="", help="context groups to leave out one at a time, e.g. none,description")
    parser.add_argument("--rules", default="off", help="off, on, or off,on (%(default)s: as the chat runs)")
    parser.add_argument("--repeats", type=int, default=1, help="run every question this many times")
    parser.add_argument("--workers", type=int, default=SETTINGS["benchmark"]["suite"]["workers"],
                        help="concurrent conversations (%(default)s)")
    parser.add_argument("--limit", type=int, help="only the first N questions of the CSV")
    parser.add_argument("--output", default=SETTINGS["results_dir"], help="folder for the results (%(default)s)")
    parser.add_argument("--no-similarity", action="store_true", help="skip the BGE-M3 score of expected_answer")
    parser.add_argument("--no-answer", action="store_true",
                        help="stop after the search: score routing and search only, no answer model")
    args = parser.parse_args()
    if args.repeats < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--repeats and --limit must be positive")
    if args.workers < 1:
        parser.error("--workers must be positive")
    rules = {"off": False, "on": True}
    if any(value not in rules for value in words(args.rules)):
        parser.error("--rules takes off, on or off,on")
    args.rules = [rules[value] for value in words(args.rules)]
    return args


def load_pipeline():
    """The same setup as the chat (ui/server.py), without the chat loop."""
    from models.llm import start_llm
    from orchestrator import nodes
    from retrieval.bm25 import BM25Search

    search = BM25Search()
    start_llm()
    nodes.PRINT_SEARCH = False  # the printed search plan is not part of the pipeline
    return search


def similarity_of(encoder):
    """A function scoring the meaning similarity of two texts, or None to skip it."""
    if encoder is None:
        return lambda first, second: None
    from eval.semantics import _cosine

    def similarity(first, second):
        if not first or not second:
            return None
        vectors = encoder.encode([first, second])
        return round(_cosine(vectors[0], vectors[1]), 4)
    return similarity


def run_all(cases, variants, search, routers, repeats, similarity, progress=None, graphs=None, done=None, workers=1,
            *, require_gpu=False):
    """Every question of every variant, chat by chat. Returns the scored runs.

    The variants run one after the other (not interleaved), so each model is
    loaded once; the repeats of a variant run back to back. progress, if given,
    is called with (variant, repeat, case) before each question; done with the
    scored run right after it, so it can be saved at once; graphs is a dict to
    share the built graphs between calls.

    A variant with "answer": False is scored on routing and search only: its
    questions stop before the answer model. A turn that a later turn of the same
    chat builds on is still answered, so the follow-up gets the same history as
    in the chat (the router reads the earlier reply).

    With require_gpu, a CPU fallback stops the benchmark before saving the
    affected question and prevents workers from starting further questions.
    """
    from orchestrator.graph import build_graph

    graphs, runs = ({} if graphs is None else graphs), []
    chats = case_file.conversations(cases)
    callback_lock = Lock()
    gpu_failed = Event()
    for variant in variants:
        router = routers.get(variant["router"], variant["router_think"])
        gpu_models = {}
        if require_gpu:
            from models.llm import HOST
            from retrieval.dense import DEFAULT_MODEL, OllamaEncoder

            embedding = OllamaEncoder(DEFAULT_MODEL)
            gpu_models[HOST] = {variant["answer_model"]}
            if variant.get("router_provider") != "google":
                gpu_models[HOST].add(router.model)
            gpu_models.setdefault(embedding.host, set()).add(embedding.model)
            for host, models in gpu_models.items():
                check_gpu(host, models)
        if id(router) not in graphs:  # one graph per router, shared by its variants
            graphs[id(router)] = build_graph(search, router)
        graph = graphs[id(router)]
        with setups.applied(variant, search, router):
            for repeat in range(1, repeats + 1):
                def run_chat(chat):
                    history = []
                    chat_runs = []
                    for turn, case in enumerate(chat, start=1):
                        write_answer = variant.get("answer", True) or turn < len(chat)
                        with callback_lock:
                            if gpu_failed.is_set():
                                break
                            print(f"\n=== {variant['name']} | run {repeat}/{repeats} | {case['id']}: {case['question']}")
                            if progress:
                                progress(variant, repeat, case)
                        previous = history[-1][1] if history else None
                        observation, reply = observe(graph, case["question"], history, case.get("response_language"),
                                                     write_answer=write_answer)
                        if not observation.get("context") and previous and observation.get("path") == "direct_answer":
                            # a direct answer in a chat got the earlier answer and its search details
                            observation["context"] = previous
                        if reply:
                            history.append(reply)
                        scores = score(case, observation, previous,
                                       similarity(case["expected_answer"], observation.get("answer")))
                        result = record(variant, repeat, turn, case, observation, scores)
                        with callback_lock:
                            if gpu_failed.is_set():
                                break
                            try:
                                for host, models in gpu_models.items():
                                    check_gpu(host, models)
                            except OllamaGpuError:
                                gpu_failed.set()
                                raise
                            chat_runs.append(result)
                            if done:
                                done(result)
                    return chat_runs

                if workers == 1:
                    for chat in chats:
                        runs.extend(run_chat(chat))
                else:
                    with ThreadPoolExecutor(max_workers=workers) as executor:
                        for chat_runs in executor.map(run_chat, chats):
                            runs.extend(chat_runs)
    return runs


def record(variant, repeat, turn, case, observation, scores):
    """One run as a flat dict: who ran it, what was asked, what happened and how it scored."""
    timing = observation.pop("timing", {}) or {}
    return {
        "variant": variant["name"], "setup": variant["setup"], "repeat": repeat, "turn": turn,
        **{key: case.get(key) for key in ("id", "question", "language", "response_language", "category", "conversation", "expected_tool",
                                      "human_label", "failure_category", "notes")},
        **observation, **timing, **scores,
    }


def print_overview(rows):
    for row in rows:
        if row["by"] != "all":
            continue
        print(f"\n{row['variant']}  ({row['runs']} runs, {row['errors']} errors)")
        for key in summary.SCORES:
            if row[key] is not None:
                low, high = row[f"{key}_ci"] or (None, None)
                interval = f"  [{low:.0%}-{high:.0%}]" if low is not None else ""
                print(f"  {key:30} {row[key]:7.1%}{interval}  (of {row[f'{key}_n']})")
        total = row["total_seconds"] or {}
        if total:
            print(f"  {'seconds':30} mean {total['mean']:.2f}  median {total['median']:.2f}  p95 {total['p95']:.2f}")


def main():
    args = arguments()
    cases = case_file.read_cases(args.cases)[:args.limit]
    if not cases:
        raise SystemExit(f"{args.cases} has no questions")
    args.questions = len(cases)
    variants = setups.variants(words(args.setups), words(args.retrievers), numbers(args.search_limits),
                               numbers(args.final_limits), args.rules, optional(args.bm25_drops),
                               optional(args.context_drops))
    for variant in variants:
        variant["answer"] = not args.no_answer
    print(f"{len(cases)} questions x {len(variants)} variants x {args.repeats} repeats "
          f"= {len(cases) * len(variants) * args.repeats} runs")
    for variant in variants:
        print(f"  {variant['name']}: router {variant['router']}, answer {variant['answer_model']}, "
              f"{variant['retrievers']}, search {variant['search_limit']}, final {variant['final_limit']}, "
              f"rules {'on' if variant['rules'] else 'off'}"
              + ("" if variant["answer"] else ", no answer"))

    created = report.created_now()
    search = load_pipeline()
    encoder = None
    if not args.no_similarity and any(case["expected_answer"] for case in cases):
        from retrieval.dense import DEFAULT_MODEL, OllamaEncoder
        encoder = OllamaEncoder(DEFAULT_MODEL)

    started = time.time()
    runs = run_all(cases, variants, search, setups.Routers(), args.repeats, similarity_of(encoder),
                   workers=args.workers)
    tables = summary.summarize(runs, SETTINGS["benchmark"]["bootstrap_samples"])
    print_overview(tables)

    results = {
        "meta": dict(report.meta(args, case_file.file_hash(args.cases), variants, search, created),
                     workers=args.workers, seconds=round(time.time() - started, 1)),
        "summary": tables,
        **summary.broadcasters(runs),
        "comparisons": summary.compare(runs),
        "runs": runs,
    }
    path, table = report.write(project_path(args.output), results)
    print(f"\nResults: {path}\nOne row per run (fill in human_label and failure_category): {table}")


if __name__ == "__main__":
    main()
