"""The final results of a suite run: automatic scores, hand grades, heatmaps and timings, for the report.

    python -m eval.benchmark.final v003_20261125-1004   # or "Make the final results" on the benchmark page

Run it when the grading is done (it can be run again: it overwrites). It reads
the run's raw/results.json and every grader's grades, and writes the run's
final/ folder (eval/benchmark_runs/<run>/final/), which is committed:

    final.json            everything below, with the settings and the freeze record
    summary.md            the main tables, ready to copy into the report
    tables/*.csv          one table per experiment, the hand grades, agreement, timings
    heatmaps/*.svg        metric correlations and the ablations

What it computes:

  hand grades        per pipeline of the graded experiment: per criterion the mean grade (1 good,
                     3 bad), the share graded 1 and how many could not be assessed, with a 95%
                     interval. Several graders of one answer are averaged first.
  pooled ranking     the programmes of every question were graded once, in a pool of everything
                     any pipeline found. The consensus grade (median of the graders) is the
                     relevance: 1 -> gain 2, 2 -> 1, 3 -> 0. For every pipeline of every
                     experiment: pooled nDCG@5 (the ideal is the best of the whole pool, so a
                     programme the pipeline missed counts against it), precision@5 and recall
                     (share of the pool's fitting programmes it found). Programmes nobody could
                     assess are left out.
  agreement          weighted Cohen's kappa and exact agreement per criterion and for the pool
  similarity         ROC AUC: does each automatic similarity separate answers graded 1 for Correct
                     (and Supported) from the rest?
  correlations       Spearman correlation between every automatic score, hand grade and time,
                     over the answers of the graded experiment (heatmap)
  ablations          per experiment, every pipeline's scores minus the base pipeline's (heatmap)
  timings            per pipeline: seconds per component (route, search, answer ...) and from the
                     question to the answer; when every phase of the run started and ended
"""

import argparse
import csv
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from config import load_yaml, project_path
from eval.benchmark import grading
from eval.benchmark import runs as run_files
from eval.benchmark import summary
from eval.benchmark.experiments import KINDS, METRICS, describe
from eval.benchmark.stats import bootstrap_ci, spread
from eval.metrics import dcg, roc_auc

SETTINGS = load_yaml("eval.yaml")
POOL_K = 5

# the automatic scores shown per experiment (summary.py), and how they are labelled
AUTOMATIC = {
    "tool_ok": "Right tool", "filters_f1": "Filters F1", "requirements_share": "Meets filters",
    "found_ndcg": "nDCG (expected titles)", "ranking_ndcg": "nDCG@10 before cut", "citations_valid": "Valid citations",
    "question_answer_similarity": "Question-answer similarity",
    "answer_programmes_similarity": "Answer-programme similarity", "reply_language_ok": "Right reply language",
    "no_results_ok": "No programmes cited or shown", "explanation_grounded": "Explanation grounded",
}
POOLED = {"pooled_ndcg": "Pooled nDCG@5", "pooled_precision": "Pooled precision@5", "pooled_recall": "Pooled recall"}
HUMAN = {f"human_{c['key']}": f"Hand: {c['label']}" for c in grading.CRITERIA}
TIMES = {"query_to_answer_seconds": "Question to answer (s)", "total_seconds": "Total (s)",
         "first_token_seconds": "First word (s)"}


# every per-question metric an experiment can name (experiments.py), not the fine-tuning ones
RUN_METRICS = [key for key in METRICS if key not in ("parsed", "tool", "exact", "f1")]
LABELS = {**{key: METRICS[key][0] for key in METRICS}, **AUTOMATIC, **POOLED, **HUMAN, **TIMES}


def final_folder(name):
    """The final/ folder of a run (runs.py)."""
    return run_files.final_folder(grading.suite_folder(name))


def mean(values):
    values = [float(v) for v in values if v is not None]
    return sum(values) / len(values) if values else None


def rounded(value, digits=4):
    return None if value is None else round(value, digits)


# ---------------------------------------------------------------------------
# Hand grades: per answer (graders averaged) and the pooled relevance
# ---------------------------------------------------------------------------

def consensus_pool(everyone):
    """{question: {uid: grade}}: the median grade of the graders who could assess it."""
    grades = defaultdict(lambda: defaultdict(list))
    for mine in everyone.values():
        for question, programmes in mine["pool"].items():
            for uid, value in programmes.items():
                if value in grading.GRADES:
                    grades[question][uid].append(value)
    return {question: {uid: statistics.median_high(values) for uid, values in programmes.items()}
            for question, programmes in grades.items()}


def pooled_scores(run, judged, k=POOL_K):
    """Pooled nDCG@k, precision@k and recall of one run against the consensus grades of its question.

    judged: {uid: consensus grade} of the programmes somebody could assess. A programme nobody
    could assess (only "can't assess") is not counted as irrelevant: it is left out of the
    ranking and the others move up (a condensed list), so missing information neither helps
    nor hurts a pipeline.

    An empty result list counts: it scores 0 when the pool has fitting programmes it should
    have found. Only when nothing in the pool fits is there nothing to score (None).
    """
    if not judged:
        return {key: None for key in POOLED}
    gains = {uid: 3 - grade for uid, grade in judged.items()}
    found = [str(p.get("uid")) for p in run.get("found") or []]
    assessed = [uid for uid in found if uid in gains]  # the condensed list
    top = [gains[uid] for uid in assessed[:k]]
    ideal = dcg(sorted(gains.values(), reverse=True), k)
    relevant = {uid for uid, gain in gains.items() if gain > 0}
    if not relevant:
        return {key: None for key in POOLED}
    return {
        "pooled_ndcg": dcg(top, k) / ideal if ideal else 0.0,
        "pooled_precision": sum(gain > 0 for gain in top) / k,
        "pooled_recall": len(relevant & set(found)) / len(relevant),
    }


def human_scores(key, everyone):
    """Per criterion: the mean of the graders' grades of one answer (can't assess left out), and the count of na."""
    values, missing = defaultdict(list), defaultdict(int)
    for mine in everyone.values():
        grade = mine["answers"].get(key)
        for criterion, value in ((grade or {}).get("criteria") or {}).items():
            if value in grading.GRADES:
                values[criterion].append(value)
            else:
                missing[criterion] += 1
    scores = {f"human_{c}": mean(values[c]) for c in grading.CRITERION_KEYS}
    scores.update({f"human_{c}_na": missing[c] for c in grading.CRITERION_KEYS})
    failures = [mine["answers"][key].get("failure") for mine in everyone.values()
                if key in mine["answers"] and mine["answers"][key].get("failure")]
    scores["human_failures"] = failures
    scores["human_graders"] = sum(key in mine["answers"] for mine in everyone.values())
    return scores


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

def with_interval(values, samples):
    values = [float(v) for v in values if v is not None]
    if not values:
        return {"mean": None, "ci": None, "n": 0}
    return {"mean": rounded(sum(values) / len(values)), "ci": bootstrap_ci(values, samples), "n": len(values)}


def variant_table(runs, variants, samples):
    """One row per pipeline: automatic, pooled, hand and time scores, each with mean, interval and count."""
    rows = []
    for variant in variants:
        members = [run for run in runs if run["variant"] == variant]
        row = {"variant": variant, "runs": len(members), "errors": sum(bool(r.get("error")) for r in members)}
        for key in dict.fromkeys(RUN_METRICS + list(AUTOMATIC) + list(POOLED) + list(HUMAN) + list(TIMES)):
            row[key] = with_interval([r.get(key) for r in members], samples)
        for key in HUMAN:
            row[f"{key}_share_1"] = rounded(mean([None if r.get(key) is None else float(r[key] <= 1.0)
                                                  for r in members]))
            row[f"{key}_cant_assess"] = sum(r.get(f"{key}_na", 0) for r in members)
        for key in TIMES:
            row[f"{key}_spread"] = spread(r.get(key) for r in members)  # median, p95 ... of the times
        parts = defaultdict(list)
        for run in members:
            for component, seconds in (run.get("component_seconds") or {}).items():
                parts[component].append(seconds)
        row["seconds_per_component"] = {component: spread(values) for component, values in parts.items()}
        rows.append(row)
    return rows


def ranks(values):
    """Ranks 1..n, ties get their average rank (for Spearman)."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    result = [0.0] * len(values)
    position = 0
    while position < len(order):
        end = position
        while end + 1 < len(order) and values[order[end + 1]] == values[order[position]]:
            end += 1
        for i in range(position, end + 1):
            result[order[i]] = (position + end) / 2 + 1
        position = end + 1
    return result


def spearman(first, second):
    pairs = [(a, b) for a, b in zip(first, second) if a is not None and b is not None]
    if len(pairs) < 3:
        return None
    a, b = ranks([float(p[0]) for p in pairs]), ranks([float(p[1]) for p in pairs])
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    sa, sb = math.sqrt(sum((x - ma) ** 2 for x in a)), math.sqrt(sum((y - mb) ** 2 for y in b))
    return None if not sa or not sb else round(cov / (sa * sb), 3)


def correlations(runs):
    """Spearman correlation between every pair of scores, over these runs. Hand grades: lower is better."""
    labels = {**AUTOMATIC, **POOLED, **HUMAN, **TIMES}
    keys = [key for key in labels if sum(run.get(key) is not None for run in runs) >= 3]
    matrix = [[spearman([run.get(a) for run in runs], [run.get(b) for run in runs]) for b in keys] for a in keys]
    return {"keys": keys, "labels": [labels[key] for key in keys], "matrix": matrix}


def ablation(rows, base, keys=None):
    """Every pipeline's mean scores minus the base pipeline's (the heatmap of an experiment).

    keys: the experiment's own metrics (experiments.py); all scores when None.
    """
    keys = keys or list(AUTOMATIC) + list(POOLED) + list(HUMAN) + ["query_to_answer_seconds"]
    reference = next((row for row in rows if row["variant"] == base), None)

    def value(row, key):
        return (row.get(key) or {}).get("mean")  # a score's mean, or the mean of the time's spread

    keys = [key for key in keys if any(value(row, key) is not None for row in rows)]
    labels = LABELS
    matrix = []
    for row in rows:
        line = []
        for key in keys:
            mine, theirs = value(row, key), value(reference, key) if reference else None
            line.append(None if mine is None or theirs is None else round(mine - theirs, 4))
        matrix.append(line)
    base_name = (reference or {}).get("tag") or base  # pl1 rather than "default"
    return {"base": base_name, "rows": [row.get("label") or row["variant"] for row in rows], "keys": keys,
            "labels": [labels[key] for key in keys], "matrix": matrix}


def similarity_auc(runs):
    """Does each automatic similarity separate answers graded 1 (on average) from the rest?"""
    result = {}
    for criterion in ("human_correct", "human_supported"):
        for name in ("expected_answer_similarity", "question_answer_similarity", "answer_programmes_similarity"):
            pairs = [(run.get(name), run.get(criterion) <= 1.0) for run in runs
                     if run.get(name) is not None and run.get(criterion) is not None]
            auc = roc_auc([p[0] for p in pairs], [p[1] for p in pairs])
            result[f"{name} vs {criterion}"] = {"pairs": len(pairs), "roc_auc": rounded(auc)}
    return result


# ---------------------------------------------------------------------------
# Heatmaps as SVG (no plotting library needed)
# ---------------------------------------------------------------------------

def colour(value, scale):
    """Blue for positive, red for negative, white at 0; scale is the value of full colour."""
    if value is None:
        return "#eeeeee"
    t = max(-1.0, min(1.0, value / scale)) if scale else 0.0
    if t >= 0:
        return f"rgb({int(255 - 200 * t)},{int(255 - 140 * t)},255)"
    return f"rgb(255,{int(255 + 150 * t)},{int(255 + 170 * t)})"


def escape(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def heatmap_svg(title, rows, columns, matrix, scale=1.0, note="", per_column=False):
    """A heatmap; per_column gives every column its own colour scale (scores and seconds side by side)."""
    if not rows or not columns:  # nothing was measured: say so instead of failing
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="420" height="50" font-family="system-ui, sans-serif">'
                f'<text x="10" y="30" font-size="13">{escape(title)}: nothing measured</text></svg>')
    if per_column:
        scales = [max((abs(line[j]) for line in matrix if line[j] is not None), default=0) or 1.0
                  for j in range(len(columns))]
    else:
        scales = [scale] * len(columns)
    cell, left, top = 46, 12 + 7 * max(len(r) for r in rows), 30 + 6 * max(len(c) for c in columns)
    width, height = left + cell * len(columns) + 20 + 4 * max(len(c) for c in columns), top + cell * len(rows) + 50
    width = max(width, 20 + 8 * len(title), 20 + 6 * len(note))  # the title and the note fit too
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'font-family="system-ui, sans-serif" font-size="11">',
             f'<rect width="100%" height="100%" fill="#ffffff"/>',
             f'<text x="10" y="18" font-size="14" font-weight="600">{escape(title)}</text>']
    for j, column in enumerate(columns):
        x = left + j * cell + cell / 2
        parts.append(f'<text transform="translate({x},{top - 6}) rotate(-50)" fill="#333">{escape(column)}</text>')
    for i, row in enumerate(rows):
        y = top + i * cell
        parts.append(f'<text x="{left - 6}" y="{y + cell / 2 + 4}" text-anchor="end" fill="#333">{escape(row)}</text>')
        for j, value in enumerate(matrix[i]):
            x = left + j * cell
            parts.append(f'<rect x="{x}" y="{y}" width="{cell - 2}" height="{cell - 2}" fill="{colour(value, scales[j])}"/>')
            text = "" if value is None else f"{value:.2f}"
            parts.append(f'<text x="{x + cell / 2 - 1}" y="{y + cell / 2 + 4}" text-anchor="middle" '
                         f'font-size="10" fill="#111">{text}</text>')
    parts.append(f'<text x="10" y="{height - 12}" fill="#555">{escape(note)}</text></svg>')
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                             for k, v in row.items()})


def flat_row(row):
    """A table row with mean and interval as separate columns, for the CSV."""
    flat = {}
    for key, value in row.items():
        if isinstance(value, dict) and "mean" in value and "ci" in value:
            flat[key] = value["mean"]
            flat[f"{key}_low"], flat[f"{key}_high"] = (value["ci"] or (None, None))
            flat[f"{key}_n"] = value["n"]
        elif isinstance(value, dict) and "median" in value:
            flat[f"{key}_mean"], flat[f"{key}_p95"] = value.get("mean"), value.get("p95")
        elif not isinstance(value, dict):
            flat[key] = value
    return flat


def number(value, percent=False):
    if value is None:
        return "-"
    return f"{value:.0%}" if percent else f"{value:.2f}"


def about(tag):
    """The description of an experiment (experiments.py) with its metrics spelled out."""
    return describe(tag)


def by_kind(metric_details):
    """The metrics of an experiment in groups of the same kind (faithfulness, fact check ...), in KINDS order."""
    groups = {}
    for metric in metric_details:
        groups.setdefault(metric["kind"], []).append(metric)
    return [(kind, KINDS[kind], groups[kind]) for kind in KINDS if kind in groups]


def pipeline_label(variant):
    """A readable name: a whole setup with its models, anything else as named."""
    if variant.get("router") and variant.get("name") == variant.get("setup"):
        return f"{variant['name']} (router {variant['router']}, answer {variant.get('answer_model')})"
    return variant.get("name")


def finetune_rows(table):
    """dm1 as rows: per metric before, after and the change (all questions)."""
    rows = []
    for row in (table or {}).get("summary") or []:
        if row.get("by") == "all":
            for key in ("parsed", "tool", "exact", "f1"):
                if key in (row.get("base") or {}):
                    rows.append({"metric": key, "label": METRICS[key][0], "questions": row.get("n"),
                                 "before": row["base"][key], "after": row["finetuned"][key],
                                 "change": (row.get("change") or {}).get(key)})
    # the routers' time to first token, mean seconds per question
    speed = (table or {}).get("speed") or {}
    before = ((speed.get("base") or {}).get("ttft_seconds") or {}).get("mean")
    after = ((speed.get("finetuned") or {}).get("ttft_seconds") or {}).get("mean")
    if before is not None or after is not None:
        rows.append({"metric": "router_ttft_seconds", "label": METRICS["router_ttft_seconds"][0],
                     "better": "lower", "before": before, "after": after,
                     "change": None if before is None or after is None else round(after - before, 4)})
    return rows


def markdown_tables(lines, info, table):
    """One table per kind of metric, so a long list of metrics stays readable."""
    arrow = {"higher": "↑", "lower": "↓"}
    for _, title, metrics in by_kind(info["metric_details"]):
        lines += [f"**{title}**", "",
                  "| Pipeline | " + " | ".join(f"{m['label']} {arrow[m['better']]}" for m in metrics) + " |",
                  "|---" * (len(metrics) + 1) + "|"]
        for row in table:
            lines.append(f"| {row.get('label') or row['variant']} | "
                         + " | ".join(number((row.get(m["key"]) or {}).get("mean")) for m in metrics) + " |")
        lines.append("")


def markdown(final):
    """The overview and every experiment's tables as Markdown, ready for the report."""
    lines = [f"# Final results: {final['suite']}", "",
             f"Made {final['made']}. {final['grading']['graded_answers']} of {final['grading']['answers']} answers "
             f"graded by {', '.join(final['grading']['graders']) or 'nobody'}. Catalogue frozen at "
             f"{final['freeze'].get('frozen_at')}; changed during the run: {final['freeze'].get('changed_during_run')}.",
             "", "## Overview", "", "| Tag | Experiment | Question | Metrics |", "|---|---|---|---|"]
    for info in final["overview"]:
        lines.append(f"| {info['tag']} | {info['title']} | {info.get('question', '')} | "
                     f"{', '.join(m['label'] for m in info['metric_details'])} |")
    lines += ["", "↑ higher is better, ↓ lower is better. Hand grades: 1 good, 3 bad. Values are means; the 95% "
              "intervals are in final.json and tables/.", ""]
    pipelines_done = False
    for info in final["overview"]:
        tag = info["tag"]
        if info["group"] == "pl":
            if pipelines_done or "pl" not in final["experiments"]:
                continue
            pipelines_done = True
            info = final["experiments"]["pl"]["about"]
            lines += [f"## pl: {info['title']}", ""]
            lines += [f"- **{t['tag']}** {t['title']}: {t['question']}" for t in final["overview"] if t["group"] == "pl"]
            lines += ["", f"**Question.** {info['question']}", "", f"**Why.** {info['why']}", "",
                      f"**How to read it.** {info['read']}", ""]
            markdown_tables(lines, info, final["experiments"]["pl"]["table"])
            continue
        lines += [f"## {tag}: {info['title']}", "", f"**Compares** {info.get('compares', '')}.", "",
                  f"**Question.** {info.get('question', '')}", "", f"**Why.** {info.get('why', '')}", "",
                  f"**How to read it.** {info.get('read', '')}", ""]
        if tag == (final.get("finetune") or {}).get("tag"):
            rows = finetune_rows(final["finetune"])
            if final["finetune"].get("error"):
                lines += [f"Not run: {final['finetune']['error']}", ""]
            elif rows:
                lines += ["| Metric | Before | After | Change |", "|---|---|---|---|"]
                lines += [f"| {r['label']} {'↓' if r.get('better') == 'lower' else '↑'} | {number(r['before'])} | "
                          f"{number(r['after'])} | {number(r['change'])} |" for r in rows]
                outcomes = final["finetune"].get("outcomes") or {}
                lines += ["", f"Fixed {outcomes.get('fixed', '-')} and broke {outcomes.get('broken', '-')} "
                              "of the test questions.", ""]
            continue
        if tag in final["experiments"]:
            markdown_tables(lines, info, final["experiments"][tag]["table"])
    lines += ["## Agreement between graders", "", "| Row | Pairs | Same grade | Kappa |", "|---|---|---|---|"]
    for key, value in final["grading"]["agreement"].items():
        lines.append(f"| {key} | {value['pairs']} | {number(value['exact'], True)} | {number(value['kappa'])} |")
    lines += ["", "Pooled nDCG ranks against every programme any pipeline found for the question, graded once by "
              "the team; it does not cover programmes no pipeline found.", ""]
    return "\n".join(lines)


def make_final(name, folder=None):
    """Compute and write the final results of a suite run; returns the final.json path."""
    suite = grading.suite_folder(name, folder)
    results = grading.load_results(suite)
    everyone = grading.all_grades(suite)
    samples = SETTINGS["benchmark"]["bootstrap_samples"]
    plan = results["meta"]["plan"]
    graded = grading.graded_tags(plan)
    pool = consensus_pool(everyone)

    runs = []
    for run in results["runs"]:
        run = dict(run, **pooled_scores(run, pool.get(run["id"], {})))
        run.update(human_scores(grading.run_key(run), everyone))
        runs.append(run)

    base = results["meta"]["suite"]["base_setup"]  # the base pipeline's name is its setup: nothing changed
    labels = {variant.get("name"): pipeline_label(variant) for variant in plan.get("variants") or []}
    experiments = {}
    # a whole pipeline experiment with no pipeline in it (a cut-off plan) is left out
    pipelines = [tag for tag, names in plan["experiments"].items() if about(tag)["group"] == "pl" and names]
    for experiment, variants in plan["experiments"].items():
        if experiment in pipelines:
            continue  # the whole pipelines are one comparison, below
        members = [run for run in runs if run["variant"] in variants]
        table = variant_table(members, variants, samples)
        for row in table:
            row["label"] = labels.get(row["variant"], row["variant"])
        info = about(experiment)
        experiments[experiment] = {"about": info, "variants": variants, "table": table,
                                   "ablation": ablation(table, base, info["metrics"] or None),
                                   "automatic": (results.get("experiments") or {}).get(experiment)}
    if pipelines:
        # every ticked pl pipeline in one table, each row named by its tag
        tag_of = {plan["experiments"][tag][0]: tag for tag in pipelines}
        variants = list(tag_of)
        members = [run for run in runs if run["variant"] in tag_of]
        table = variant_table(members, variants, samples)
        for row in table:
            row["label"] = f"{tag_of[row['variant']]}: {about(tag_of[row['variant']])['title']}"
            row["tag"] = tag_of[row["variant"]]
        info = about("pl")
        experiments["pl"] = {"about": info, "tags": pipelines, "variants": variants, "table": table,
                             "ablation": ablation(table, base if base in tag_of else variants[0], info["metrics"]),
                             "comparisons": summary.compare(members)}
    graded_names = {name for tag in graded for name in plan["experiments"].get(tag, [])}
    graded_runs = [run for run in runs if run["variant"] in graded_names]
    progress = grading.grading_progress(suite)
    final = {
        "suite": name, "made": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "meta": results["meta"], "freeze": results["meta"].get("freeze") or {},
        "phases": results.get("phases"), "graded_experiments": graded,
        "grading": {"graders": sorted(everyone), "graded_answers": sum(run["human_graders"] > 0 for run in graded_runs),
                    "answers": len(graded_runs), "pools": len(pool), "progress": progress["graders"],
                    "agreement": progress["agreement"], "complete": progress["complete"]},
        "experiments": experiments,
        "correlations": correlations(graded_runs),
        "similarity": similarity_auc(graded_runs),
        "failures": {variant: dict(sorted(
            ((f, sum(f in run["human_failures"] for run in graded_runs if run["variant"] == variant))
             for f in grading.FAILURES), key=lambda item: -item[1]))
            for variant in sorted(graded_names)},
        "broadcasters": results.get("broadcasters"), "shown_by_language": results.get("shown_by_language"),
        "finetune": results.get("finetune"),
        "finetune_rows": finetune_rows(results.get("finetune")),
        # every experiment that ran, in the config's order, with its reason and metrics
        "overview": [about(tag) for tag in plan.get("selected") or list(plan["experiments"])],
        "pool": pool,
    }

    out = run_files.final_folder(suite)
    (out / "tables").mkdir(parents=True, exist_ok=True)
    (out / "heatmaps").mkdir(parents=True, exist_ok=True)
    for experiment, data in experiments.items():
        write_csv(out / "tables" / f"{experiment}.csv", [flat_row(row) for row in data["table"]])
        if len(data["table"]) > 1:
            heat = data["ablation"]
            (out / "heatmaps" / f"{experiment}.svg").write_text(heatmap_svg(
                f"{experiment} {data['about']['title']}: difference from {heat['base']}", heat["rows"],
                heat["labels"], heat["matrix"],
                per_column=True, note="Blue: higher than the base pipeline, red: lower (each column its own scale). "
                                      "Hand grades and seconds: lower is better."),
                encoding="utf-8")
    write_csv(out / "tables" / "agreement.csv", [{"row": k, **v} for k, v in final["grading"]["agreement"].items()])
    write_csv(out / "tables" / "timings.csv", [
        {"experiment": e, "variant": row["variant"], "component": component, **value}
        for e, data in experiments.items() for row in data["table"]
        for component, value in row["seconds_per_component"].items()])
    write_csv(out / "tables" / "phases.csv", results.get("phases") or [])
    corr = final["correlations"]
    if corr["keys"]:
        (out / "heatmaps" / "correlations.svg").write_text(heatmap_svg(
            "Spearman correlation between scores (graded answers)", corr["labels"], corr["labels"], corr["matrix"],
            note="Hand grades: 1 good, 3 bad, so a good automatic score correlates negatively with them."),
            encoding="utf-8")
    (out / "summary.md").write_text(markdown(final), encoding="utf-8")
    path = out / "final.json"
    path.write_text(json.dumps(final, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    run_files.write_manifest(suite, final_made=final["made"], graders=final["grading"]["graders"])
    run_files.update_index(suite.parent)
    return path


def main():
    parser = argparse.ArgumentParser(prog="python -m eval.benchmark.final", description=__doc__.splitlines()[0])
    parser.add_argument("suite", help="the run, e.g. v003_20261125-1004 (eval/benchmark_runs/index.json)")
    path = make_final(parser.parse_args().suite)
    print(f"Final results: {path.parent}")


if __name__ == "__main__":
    main()
