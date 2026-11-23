"""
Benchmark: run a CSV of questions through the chat pipeline and score them.

    python -m eval.benchmark                                # eval/cases/benchmark.csv, FunctionGemma router
    python -m eval.benchmark --cases eval/cases/mine.csv
    python -m eval.benchmark --router both --repeats 3      # FunctionGemma and the LLM (gpt-oss) as router
    python -m eval.benchmark --limit 5                      # the first 5 questions only

Every question runs through orchestrator.answer_query(): the same graph as the
chat, with routing, search, fusion, the answer and its checks. With --router
both, each question runs with both routers after each other, so they see the
same server load. Needs the school network or VPN.

The CSV (eval/cases/benchmark.csv is the example). Only "question" is required;
an empty cell is not checked, so a row can test only the routing, or only the
answer.

    id                   a name for the row (default: its line number)
    question             what the user asks
    language             en, da, de, ca ... (for the summary per language)
    conversation         rows with the same value are turns of one chat, run in
                         file order: later turns get the earlier answers and their
                         search details as history, like in the chat page
    expected_tool        search_db or llm_answer
    expected_query       the search words the router should give
    expected_filters     field=value; field=value   for example
                         source=ard; audio_language=de; max_duration_minutes=30
                         "none" means: no filters at all
    expected_titles      titles that should be found, separated by |
                         (a title matches when it is part of a programme title, any case)
    expected_answer      a reference answer; scored by meaning similarity (BGE-M3)
    answer_must_contain  words or phrases the answer must contain, separated by |
    notes                free text, copied to the results

Writes eval/results/benchmark_<time>.json (settings, a summary per router,
language and expected tool, and every run) and the same runs as a .csv for a
spreadsheet.
"""

import argparse
import csv
import json
import re
import statistics
import time
from collections import defaultdict
from pathlib import Path

from config import load_yaml, project_path
from eval.metrics import mean

RESULTS_DIR = project_path(load_yaml("eval.yaml")["results_dir"])
DEFAULT_CASES = project_path("eval/cases/benchmark.csv")
LABELS = {"decision_model": "FunctionGemma", "llm": "LLM router"}
COLUMNS = ("id", "question", "language", "conversation", "expected_tool", "expected_query", "expected_filters",
           "expected_titles", "expected_answer", "answer_must_contain", "notes")
TOOLS = ("search_db", "llm_answer")


# ---------------------------------------------------------------------------
# Reading the cases
# ---------------------------------------------------------------------------

def parse_filters(text):
    """ "source=ard; max_duration_minutes=30" -> {"source": "ard", ...}; "none" -> {}; "" -> None (not checked)."""
    text = (text or "").strip()
    if not text:
        return None
    if text.casefold() == "none":
        return {}
    filters = {}
    for part in re.split(r"[;\n]", text):
        if not part.strip():
            continue
        if "=" not in part:
            raise ValueError(f'filter "{part.strip()}" is not field=value')
        field, value = part.split("=", 1)
        filters[field.strip()] = value.strip()
    return filters


def split_list(text):
    return [item.strip() for item in (text or "").split("|") if item.strip()]


def read_cases(path):
    """The rows of the CSV as cases, checked so a typo fails before the models load."""
    with open(path, newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        unknown = set(reader.fieldnames or ()) - set(COLUMNS)
        if "question" not in (reader.fieldnames or ()):
            raise ValueError(f"{path}: the CSV needs a 'question' column")
        if unknown:
            raise ValueError(f"{path}: unknown columns {sorted(unknown)}; use {list(COLUMNS)}")
        cases = []
        for line, row in enumerate(reader, start=2):
            row = {key: (value or "").strip() for key, value in row.items() if key}
            if not row.get("question"):
                continue
            tool = row.get("expected_tool", "")
            if tool and tool not in TOOLS:
                raise ValueError(f"{path} line {line}: expected_tool must be one of {TOOLS}, not {tool!r}")
            try:
                filters = parse_filters(row.get("expected_filters"))
            except ValueError as error:
                raise ValueError(f"{path} line {line}: {error}") from None
            cases.append({
                "id": row.get("id") or f"line{line}",
                "question": row["question"],
                "language": row.get("language") or None,
                "conversation": row.get("conversation") or None,
                "expected_tool": tool or None,
                "expected_query": row.get("expected_query") or None,
                "expected_filters": filters,
                "expected_titles": split_list(row.get("expected_titles")),
                "expected_answer": row.get("expected_answer") or None,
                "answer_must_contain": split_list(row.get("answer_must_contain")),
                "notes": row.get("notes") or None,
            })
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: the ids must be unique")
    return cases


def conversations(cases):
    """The cases as chats: a row without conversation is a chat of its own."""
    chats, by_name = [], {}
    for case in cases:
        name = case["conversation"]
        if name is None:
            chats.append([case])
        elif name in by_name:
            by_name[name].append(case)
        else:
            by_name[name] = [case]
            chats.append(by_name[name])
    return chats


# ---------------------------------------------------------------------------
# Scoring one run
# ---------------------------------------------------------------------------

def _norm(value):
    text = str(value).strip().casefold()
    try:
        number = float(text)
        return f"{number:g}"
    except ValueError:
        return " ".join(re.findall(r"\w+", text)) or text


def _words(text):
    return set(re.findall(r"\w+", str(text or "").casefold()))


def score_route(case, route):
    """Was the tool, the search words and each filter the expected one? None: not checked."""
    route = route or {}
    tool = route.get("tool")
    scores = {"tool": tool, "tool_ok": None if case["expected_tool"] is None else tool == case["expected_tool"]}

    if case["expected_query"] is not None:
        wanted, got = _words(case["expected_query"]), _words(route.get("query"))
        hit = len(wanted & got)
        scores["query_exact"] = wanted == got
        scores["query_f1"] = (2 * hit / (len(wanted) + len(got))) if wanted or got else 1.0
    else:
        scores["query_exact"] = scores["query_f1"] = None

    expected = case["expected_filters"]
    if expected is not None:
        got = {key: value for key, value in (route.get("filters") or {}).items() if value not in (None, "", [])}
        want_pairs = {(key, _norm(value)) for key, value in expected.items()}
        got_pairs = {(key, _norm(value)) for key, value in got.items()}
        hit = len(want_pairs & got_pairs)
        precision = hit / len(got_pairs) if got_pairs else float(not want_pairs)
        recall = hit / len(want_pairs) if want_pairs else float(not got_pairs)
        scores.update(filters_exact=want_pairs == got_pairs, filters_precision=precision, filters_recall=recall,
                      filters_f1=0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall),
                      filters_missing=sorted(f"{k}={v}" for k, v in want_pairs - got_pairs),
                      filters_extra=sorted(f"{k}={v}" for k, v in got_pairs - want_pairs))
    else:
        scores.update(filters_exact=None, filters_precision=None, filters_recall=None, filters_f1=None,
                      filters_missing=None, filters_extra=None)
    return scores


def score_titles(case, found, shown):
    """Where the expected programmes ended up: given to the answer (found) and shown to the user (cited)."""
    wanted = case["expected_titles"]
    if not wanted:
        return {"titles_found": None, "titles_shown": None, "first_title_rank": None, "titles_missing": None}

    def has(titles, title):
        return any(title.casefold() in str(t).casefold() for t in titles)

    ranks = [i for i, title in enumerate(found, start=1) if any(w.casefold() in str(title).casefold() for w in wanted)]
    return {
        "titles_found": sum(has(found, title) for title in wanted) / len(wanted),
        "titles_shown": sum(has(shown, title) for title in wanted) / len(wanted),
        "first_title_rank": ranks[0] if ranks else None,
        "titles_missing": [title for title in wanted if not has(found, title)],
    }


def score_answer_text(case, answer, similarity=None):
    """The answer against the words it must contain and the reference answer."""
    must = case["answer_must_contain"]
    text = (answer or "").casefold()
    return {
        "must_contain": sum(item.casefold() in text for item in must) / len(must) if must else None,
        "must_contain_missing": [item for item in must if item.casefold() not in text] if must else None,
        "expected_answer_similarity": similarity,
    }


def timing(record):
    """Seconds per part of the pipeline, from the finished trace."""
    t = record.get("timing") or {}
    steps = {step["title"]: step["seconds"] for step in t.get("steps", [])}
    marks = t.get("marks", {})
    called, writing = marks.get("llm_called"), marks.get("llm_start_writing")
    return {
        "total_seconds": t.get("total_seconds"),
        "route_seconds": steps.get("Route query"),
        "search_seconds": steps.get("BM25 database search"),
        "fusion_seconds": steps.get("Merge sources", steps.get("Fuse results")),
        "answer_seconds": next((steps[name] for name in ("Write answer", "Direct answer") if name in steps), None),
        "first_token_seconds": writing,  # from the question until the answer starts to stream
        "llm_wait_seconds": round(writing - called, 4) if called is not None and writing is not None else None,
    }


# ---------------------------------------------------------------------------
# The summary
# ---------------------------------------------------------------------------

SCORES = ("tool_ok", "query_exact", "query_f1", "filters_exact", "filters_f1", "titles_found", "titles_shown",
          "must_contain", "expected_answer_similarity", "citations_valid", "question_answer_similarity",
          "answer_programmes_similarity")
TIMES = ("total_seconds", "route_seconds", "search_seconds", "fusion_seconds", "answer_seconds",
         "first_token_seconds", "llm_wait_seconds")
COUNTS = ("llm_calls", "input_tokens", "output_tokens")


def spread(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    p95 = values[min(len(values) - 1, round(0.95 * (len(values) - 1)))]
    return {"n": len(values), "mean": round(statistics.mean(values), 4), "median": round(statistics.median(values), 4),
            "min": round(values[0], 4), "max": round(values[-1], 4), "p95": round(p95, 4)}


def summarize(runs):
    """Per router, and per router and language / expected tool: the mean of each score and the spread of times."""
    groups = defaultdict(list)
    for run in runs:
        groups[(run["router"], "all", "all")].append(run)
        if run.get("language"):
            groups[(run["router"], "language", run["language"])].append(run)
        if run.get("expected_tool"):
            groups[(run["router"], "expected_tool", run["expected_tool"])].append(run)
    summary = []
    for (router, by, value), rows in sorted(groups.items(), key=lambda g: (g[0][0], g[0][1] != "all", g[0][1:])):
        row = {"router": router, "by": by, "value": value, "runs": len(rows), "errors": sum(bool(r["error"]) for r in rows)}
        for key in SCORES:
            values = [float(r[key]) for r in rows if r.get(key) is not None]
            row[key] = round(mean(values), 4) if values else None
            row[f"{key}_n"] = len(values)
        for key in TIMES + COUNTS:
            row[key] = spread(r.get(key) for r in rows)
        summary.append(row)
    return summary


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def run_case(graph, case, history, encoder):
    """One question through the graph; the run with its scores, and the history turn it adds."""
    from orchestrator.graph import answer_query
    from ui.pipeline import result as page_result

    started = time.time()
    try:
        trace = answer_query(graph, case["question"], history=[(q, a) for q, a in history])
    except Exception as error:  # one failing question must not stop the benchmark
        return {"error": repr(error), "total_seconds": round(time.time() - started, 3)}, None
    record, state = trace.record, getattr(trace, "state", None) or {}
    answer = state.get("answer") or record.get("answer") or ""
    route = state.get("route") or {}

    try:
        page = page_result(state, record)
    except Exception as error:
        page = {"metrics": {}, "programmes": [], "error": repr(error)}
    metrics = page.get("metrics") or {}
    entries = state.get("entries") or []
    found = [entry["movie"].get("title") for entry in entries]
    shown = [programme.get("title") for programme in page.get("programmes") or []]

    similarity = None
    if case["expected_answer"] and answer and encoder is not None:
        from eval.semantics import _cosine

        vectors = encoder.encode([case["expected_answer"], answer])
        similarity = round(_cosine(vectors[0], vectors[1]), 4)

    citations = metrics.get("citations") or {}
    calls = [event for event in record.get("operations", []) if event.get("kind") == "call"]
    run = {
        "answer": answer,
        "route": {key: route.get(key) for key in ("tool", "query", "filters", "programme_title", "mode")},
        **score_route(case, route),
        **score_titles(case, found, shown),
        **score_answer_text(case, answer, similarity),
        "found": found, "shown": shown,
        "citations_valid": citations.get("valid") if isinstance(citations, dict) else None,
        "question_answer_similarity": metrics.get("question_answer"),
        "answer_programmes_similarity": metrics.get("answer_programmes"),
        "llm_calls": len(calls),
        "input_tokens": metrics.get("input_tokens"),
        "output_tokens": metrics.get("output_tokens"),
        **timing(record),
        "error": page.get("error"),
    }
    # the next turn of the chat gets this answer with its search details, as the chat page sends it
    details = page.get("details")
    reply = f"{answer[:3000]}\n\n{details}" if details else answer[:3000]
    return run, (case["question"], reply)


def flat(run):
    """One run as a CSV row: lists and dicts as text."""
    return {key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
            for key, value in run.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--cases", default=str(DEFAULT_CASES), help="the CSV of questions (default: %(default)s)")
    parser.add_argument("--router", default="decision_model", choices=("decision_model", "llm", "both"),
                        help="who routes: FunctionGemma, the LLM, or both after each other")
    parser.add_argument("--repeats", type=int, default=1, help="run every question this many times (for timing)")
    parser.add_argument("--limit", type=int, help="only the first N questions")
    parser.add_argument("--no-similarity", action="store_true", help="skip the BGE-M3 score of expected_answer")
    args = parser.parse_args()
    if args.repeats < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--repeats and --limit must be positive")

    cases = read_cases(args.cases)[:args.limit]
    if not cases:
        parser.error(f"{args.cases} has no questions")
    print(f"{len(cases)} questions from {args.cases}")

    # same setup as orchestrator.main(), without the chat loop
    from data.downloader import download_and_prepare
    from models.decision import DecisionModel, load_decision_model
    from models.llm import MODEL as LLM_MODEL, start_llm
    from orchestrator import nodes
    from orchestrator.graph import build_graph
    from orchestrator.main import warm_up
    from retrieval.bm25 import BM25Search

    download_and_prepare()
    bm25_search = BM25Search()
    decision_model = load_decision_model()
    start_llm()
    warm_up(decision_model)
    nodes.PRINT_SEARCH = False  # the printed search plan is not part of the pipeline

    routers = {}
    if args.router in ("decision_model", "both"):
        routers["decision_model"] = decision_model
    if args.router in ("llm", "both"):
        settings = load_yaml("eval.yaml")["benchmark_router"]
        llm_router = DecisionModel(model=LLM_MODEL, num_predict=settings["num_predict"], think=settings["think"])
        llm_router.route("hi")
        routers["llm"] = llm_router
    graphs = {name: build_graph(bm25_search, router) for name, router in routers.items()}

    encoder = None
    if not args.no_similarity and any(case["expected_answer"] for case in cases):
        from retrieval.dense import DEFAULT_MODEL, OllamaEncoder
        encoder = OllamaEncoder(DEFAULT_MODEL)

    runs = []
    for repeat in range(1, args.repeats + 1):
        for chat in conversations(cases):
            histories = {name: [] for name in graphs}
            for case in chat:
                for name, graph in graphs.items():
                    print(f"\n=== {LABELS[name]} | run {repeat}/{args.repeats} | {case['id']}: {case['question']}")
                    run, turn = run_case(graph, case, histories[name], encoder)
                    if turn:
                        histories[name].append(turn)
                    runs.append({"router": name, "repeat": repeat, **case, **run})

    summary = summarize(runs)
    print("\n--- BENCHMARK ---")
    for row in summary:
        if row["by"] != "all":
            continue
        total = row["total_seconds"] or {}
        print(f"\n{LABELS[row['router']]} ({row['runs']} runs, {row['errors']} errors)")
        for key in SCORES:
            if row[key] is not None:
                print(f"  {key:30} {row[key]:7.1%}  (of {row[f'{key}_n']})")
        if total:
            print(f"  {'total seconds':30} mean {total['mean']:.2f}  median {total['median']:.2f}  p95 {total['p95']:.2f}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    report = {"meta": {"cases": str(args.cases), "questions": len(cases), "routers": list(graphs),
                       "repeats": args.repeats, "created": stamp},
              "summary": summary, "runs": runs}
    path = RESULTS_DIR / f"benchmark_{stamp}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    table = path.with_suffix(".csv")
    rows = [flat(run) for run in runs]
    with table.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(key for row in rows for key in row)))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nResults: {path}\nOne row per run: {table}")


if __name__ == "__main__":
    main()
