"""The tables of a benchmark, from the list of scored runs.

    summarize()     one row per variant and group (all, language, category, expected tool,
                    path through the graph, first turn or follow-up): the mean of every score
                    with its 95% interval, and the spread of every time and count
    broadcasters()  per variant and broadcaster: how often its programmes were given to the
                    answer and shown, and at which positions; also per question language
    compare()       every pair of variants on the same questions: McNemar for right/wrong
                    scores, the difference of means for the rest
"""

import itertools
from collections import defaultdict

from eval.benchmark.stats import bootstrap_ci, mcnemar, spread

# scores between 0 and 1 (or True/False): averaged, with a 95% interval
SCORES = ("tool_ok", "query_exact", "query_f1", "filters_exact", "filters_f1", "requirements_share",
          "found_ndcg", "found_precision", "found_hit", "found_recall", "found_reciprocal_rank", "ranking_ndcg", "ranking_precision", "ranking_hit", "ranking_recall",
          "ranking_reciprocal_rank", "titles_shown", "must_contain", "expected_answer_similarity",
          "citations_valid", "question_answer_similarity", "answer_programmes_similarity", "no_results_ok",
          "explanation_grounded", "reply_language_ok")
# right/wrong scores that McNemar can compare between two variants
BINARY = ("tool_ok", "query_exact", "filters_exact", "no_results_ok", "reply_language_ok")
# seconds, from run.timing()
TIMES = ("total_seconds", "query_to_answer_seconds", "router_ttft_seconds", "answer_ttft_seconds",
         "follow_up_seconds", "route_seconds", "search_seconds", "fusion_seconds",
         "answer_seconds", "check_seconds", "first_token_seconds", "llm_wait_seconds")
# counts per question
COUNTS = ("llm_calls", "searches", "input_tokens", "output_tokens", "cited")


def groups_of(run):
    """The groups one run belongs to, as (by, value)."""
    yield "all", "all"
    for key in ("language", "category", "expected_tool", "path"):
        if run.get(key):
            yield key, run[key]
    yield "turn", "follow-up" if run.get("turn", 1) > 1 else "first"


def summarize(runs, samples=1000):
    groups = defaultdict(list)
    for run in runs:
        for by, value in groups_of(run):
            groups[(run["variant"], by, value)].append(run)

    rows = []
    for (variant, by, value), members in sorted(groups.items(), key=lambda g: (g[0][0], g[0][1] != "all", g[0][1:])):
        row = {"variant": variant, "by": by, "value": value, "runs": len(members),
               "errors": sum(bool(run.get("error")) for run in members),
               "error_rate": round(sum(bool(run.get("error")) for run in members) / len(members), 4),
               # questions that stopped before the answer model (routing/search only, run_all)
               "answers_skipped": sum(bool(run.get("answer_skipped")) for run in members),
               "tool_error_rate": (round(sum(run["tool_ok"] is False for run in members if run.get("tool_ok") is not None) /
                                         sum(run.get("tool_ok") is not None for run in members), 4)
                                   if any(run.get("tool_ok") is not None for run in members) else None)}
        for key in SCORES:
            values = [float(run[key]) for run in members if run.get(key) is not None]
            row[key] = round(sum(values) / len(values), 4) if values else None
            row[f"{key}_ci"] = bootstrap_ci(values, samples) if values else None
            row[f"{key}_n"] = len(values)
        for key in TIMES + COUNTS:
            row[key] = spread(run.get(key) for run in members)
        # tokens spent per step of the pipeline (route, search, generate ...)
        stages = defaultdict(list)
        for run in members:
            for stage, tokens in (run.get("token_stages") or {}).items():
                stages[stage].append(sum(tokens.values()))
        row["tokens_per_stage"] = {stage: spread(values) for stage, values in sorted(stages.items())}
        # seconds per component of the pipeline (route, search, answer ...), per question
        parts = defaultdict(list)
        for run in members:
            for component, seconds in (run.get("component_seconds") or {}).items():
                parts[component].append(seconds)
        row["seconds_per_component"] = {component: spread(values) for component, values in sorted(parts.items())}
        rows.append(row)
    return rows


def broadcasters(runs):
    """How much each broadcaster is exposed: in the answer's context, on the cards, and at which positions."""
    table = defaultdict(lambda: {"questions": set(), "found": 0, "shown": 0, "positions": []})
    by_language = defaultdict(lambda: defaultdict(int))
    slots = defaultdict(int)
    for run in runs:
        key = (run["variant"], run["id"], run.get("repeat"))
        for position, programme in enumerate(run.get("found") or [], start=1):
            row = table[(run["variant"], programme.get("source"))]
            row["questions"].add(key)
            row["found"] += 1
            row["positions"].append(position)
            slots[run["variant"]] += 1
        for programme in run.get("shown") or []:
            table[(run["variant"], programme.get("source"))]["shown"] += 1
            by_language[(run["variant"], run.get("language"))][programme.get("source")] += 1

    rows = []
    for (variant, source), row in sorted(table.items(), key=lambda item: (item[0][0], str(item[0][1]))):
        positions = spread(row["positions"]) or {}
        rows.append({"variant": variant, "broadcaster": source, "questions": len(row["questions"]),
                     "found": row["found"], "shown": row["shown"],
                     "share_of_found": round(row["found"] / slots[variant], 4) if slots[variant] else None,
                     "mean_position": positions.get("mean"), "median_position": positions.get("median"),
                     "best_position": positions.get("min"), "worst_position": positions.get("max")})
    shown_by_language = [{"variant": variant, "language": language, "shown": dict(counts)}
                         for (variant, language), counts in sorted(by_language.items(), key=str)]
    return {"broadcasters": rows, "shown_by_language": shown_by_language}


def compare(runs):
    """Every pair of variants, on the questions both answered (same id and repeat)."""
    by_variant = defaultdict(dict)
    for run in runs:
        by_variant[run["variant"]][(run["id"], run.get("repeat"))] = run

    rows = []
    for first, second in itertools.combinations(sorted(by_variant), 2):
        shared = sorted(set(by_variant[first]) & set(by_variant[second]), key=str)
        pairs = [(by_variant[first][key], by_variant[second][key]) for key in shared]
        row = {"first": first, "second": second, "questions": len(pairs)}
        for key in BINARY:
            row[key] = mcnemar([(a.get(key), b.get(key)) for a, b in pairs])
        for key in ("found_ndcg", "ranking_ndcg", "expected_answer_similarity", "total_seconds", "output_tokens"):
            # a time or token count of a run with an answer is not comparable with one without
            same = [(a, b) for a, b in pairs
                    if key not in ("total_seconds", "output_tokens")
                    or bool(a.get("answer_skipped")) == bool(b.get("answer_skipped"))]
            both = [(a[key], b[key]) for a, b in same if a.get(key) is not None and b.get(key) is not None]
            row[f"{key}_difference"] = (round(sum(b - a for a, b in both) / len(both), 4) if both else None)
        rows.append(row)
    return rows
