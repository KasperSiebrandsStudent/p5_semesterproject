"""Compare the baseline and fine-tuned FunctionGemma models on the same questions.

    python -m finetune.benchmark                 # the test split, models from config/decision.yaml
    python -m finetune.benchmark --local finetune/output/filter-v2/adapter

Writes two files to the configured output directory (or --output):

    benchmark_<split>.json     both evaluations as they are, with the failures
    before_after_<split>.json  the same results laid out for tables in the report:

        meta       split, number of questions, models, dataset seed, git commit, date
        summary    one row per group (all, each language, each kind of question):
                   n and parsed/tool/exact/precision/recall/F1 for base, finetuned
                   and change (finetuned minus base)
        filter_summary  filter-only exact match, precision, recall and F1
        outcomes   how many questions fine-tuning fixed, broke, or left right/wrong
        confusion  which tool each model chose for each expected tool
        speed      seconds in all and per question for each model
        questions  every question: expected call, each model's call and score, outcome

Load it in pandas with pd.json_normalize(report["summary"]) for one flat table.
"""

import argparse
import json
import subprocess
from datetime import datetime, timezone

from config import ROOT, load_yaml
from eval.metrics import route_score
from finetune.common import load_config, path, read_jsonl
from finetune.evaluate import LocalRouter, OllamaRouter, evaluate
from models.query_builder import load_template
from models.tool import SEARCH_DB


METRICS = ("parsed", "tool", "exact", "precision", "recall", "f1")
FILTER_METRICS = ("exact", "precision", "recall", "f1")


def filter_score(expected, got, fields):
    """Score only hard filters on questions that should search the catalogue."""
    if expected["name"] != SEARCH_DB:
        return None

    def filters_only(call):
        return {"name": call["name"],
                "arguments": {key: value for key, value in (call.get("arguments") or {}).items()
                              if key in fields and value not in (None, "", [])}}

    result = route_score(filters_only(expected), filters_only(got) if got and got["name"] == SEARCH_DB else None)
    return {key: result[key] for key in FILTER_METRICS}


def outcome(base_exact, finetuned_exact):
    """What fine-tuning did to one question."""
    if finetuned_exact and not base_exact:
        return "fixed"
    if base_exact and not finetuned_exact:
        return "broken"
    return "both_right" if base_exact else "both_wrong"


def git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def before_after(split, base, finetuned, seed=None, commit=None, created=None):
    """The before/after report of two evaluate() results on the same questions."""
    groups = sorted(set(base["scores"]) | set(finetuned["scores"]),
                    key=lambda g: (g != "all", not g.startswith("language:"), g))
    summary = []
    for group in groups:
        b, f = base["scores"].get(group), finetuned["scores"].get(group)
        if not b or not f:
            continue
        by, _, value = group.partition(":")
        summary.append({
            "group": group, "by": by, "value": value or "all", "n": b["n"],
            "base": {key: round(b[key], 4) for key in METRICS},
            "finetuned": {key: round(f[key], 4) for key in METRICS},
            "change": {key: round(f[key] - b[key], 4) for key in METRICS},
        })

    questions = []
    filter_fields = {key for key, spec in load_template().items() if spec.get("mode") != "search"}
    for before, after in zip(base.get("answers") or [], finetuned.get("answers") or []):
        assert before["question"] == after["question"], "the two runs must use the same questions"
        questions.append({
            "question": before["question"], "kind": before["kind"], "language": before["language"],
            "expected": before["expected"],
            "base": {"got": before["got"], **{key: before[key] for key in METRICS},
                     "filters": filter_score(before["expected"], before["got"], filter_fields)},
            "finetuned": {"got": after["got"], **{key: after[key] for key in METRICS},
                          "filters": filter_score(before["expected"], after["got"], filter_fields)},
            "outcome": outcome(before["exact"], after["exact"]),
        })
    filter_summary = []
    for row in summary:
        eligible = [q for q in questions if q["base"]["filters"] is not None
                    and (row["by"] == "all" or q[row["by"]] == row["value"])]
        if not eligible:
            continue
        averages = {model: {key: sum(q[model]["filters"][key] for q in eligible) / len(eligible)
                            for key in FILTER_METRICS} for model in ("base", "finetuned")}
        filter_summary.append({
            "group": row["group"], "by": row["by"], "value": row["value"], "n": len(eligible),
            **{model: {key: round(value, 4) for key, value in scores.items()}
               for model, scores in averages.items()},
            "change": {key: round(averages["finetuned"][key] - averages["base"][key], 4)
                       for key in FILTER_METRICS},
        })
    outcomes = {name: sum(q["outcome"] == name for q in questions)
                for name in ("fixed", "broken", "both_right", "both_wrong")}
    n = len(questions) or (summary[0]["n"] if summary else 0)

    def speed(result):
        return {"seconds": result.get("seconds"),
                "per_question": round(result["seconds"] / n, 3) if result.get("seconds") is not None and n else None,
                # the router's time to first token (Ollama: loading and reading the prompt)
                "ttft_seconds": result.get("ttft_seconds")}

    return {
        "meta": {"split": split, "questions": n, "base_model": base["model"], "finetuned_model": finetuned["model"],
                 "dataset_seed": seed, "git_commit": commit,
                 "created": created or datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "metrics": {
                     "parsed": "share of questions where the model produced a tool call",
                     "tool": "share where it chose the right tool (search_db or llm_answer)",
                     "exact": "share with the right tool and exactly the expected arguments",
                     "precision": "share of the arguments it gave that were expected",
                     "recall": "share of the expected arguments it gave",
                     "f1": "harmonic mean of precision and recall",
                 }},
        "summary": summary,
        "filter_summary": filter_summary,
        "outcomes": outcomes,
        "confusion": {"base": base["confusion"], "finetuned": finetuned["confusion"]},
        "speed": {"base": speed(base), "finetuned": speed(finetuned)},
        "questions": questions,
    }


def main():
    decision = load_yaml("decision.yaml")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-model", default=decision["fallback_model"], help="baseline Ollama model")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--finetuned-model", default=decision["model"], help="trained Ollama model")
    target.add_argument("--local", help="trained local adapter directory")
    parser.add_argument("--split", default="test", choices=("train", "val", "test"))
    parser.add_argument("--limit", type=int, help="only the first N examples")
    parser.add_argument("--output", help="directory for the reports (default: output_dir in finetune/config.yaml)")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")

    try:
        compare(args.split, args.base_model, args.finetuned_model, args.local, args.limit, args.output)
    except ValueError as error:
        parser.error(str(error))


def compare(split="test", base_model=None, finetuned_model=None, local=None, limit=None, output=None):
    """The base and the fine-tuned router on one split; writes both reports, returns the before/after table.

    Also run by the benchmark suite (eval/benchmark/suite.py).
    """
    decision = load_yaml("decision.yaml")
    base_model = base_model or decision["fallback_model"]
    finetuned_model = finetuned_model or decision["model"]
    config = load_config()
    rows = read_jsonl(path(config["data_dir"]) / f"{split}.jsonl")[:limit]
    if not rows:
        raise ValueError("the selected dataset has no examples")

    base = OllamaRouter(base_model, training_prompt=True)
    trained = LocalRouter(local) if local else OllamaRouter(finetuned_model, training_prompt=True)
    results = {
        "base": evaluate(base, base_model, rows),
        "finetuned": evaluate(trained, local or finetuned_model, rows),
    }
    metrics = METRICS
    base_scores = results["base"]["scores"]["all"]
    trained_scores = results["finetuned"]["scores"]["all"]
    delta = {key: trained_scores[key] - base_scores[key] for key in metrics}

    print(f"\n{split} comparison ({len(rows)} examples)")
    print(f"{'model':14} {'parsed':>8} {'tool':>8} {'exact':>8} {'prec':>8} {'recall':>8} {'F1':>8}")
    for label, scores in (("base", base_scores), ("fine-tuned", trained_scores), ("change", delta)):
        percent = "+8.1%" if label == "change" else "8.1%"
        print(f"{label:14} " + " ".join(format(scores[key], percent) for key in metrics))

    table = before_after(split, results["base"], results["finetuned"],
                         seed=config["dataset"].get("seed"), commit=git_commit())
    if table["filter_summary"]:
        filters = table["filter_summary"][0]
        print(f"\nHard filters ({filters['n']} search questions)")
        print(f"{'model':14} {'exact':>8} {'prec':>8} {'recall':>8} {'F1':>8}")
        for label, key in (("base", "base"), ("fine-tuned", "finetuned"), ("change", "change")):
            percent = "+8.1%" if key == "change" else "8.1%"
            print(f"{label:14} " + " ".join(format(filters[key][metric], percent) for metric in FILTER_METRICS))

    folder = path(output or config["output_dir"])
    folder.mkdir(parents=True, exist_ok=True)
    report_path = folder / f"benchmark_{split}.json"
    raw = {name: {key: value for key, value in result.items() if key != "answers"} for name, result in results.items()}
    report = {"split": split, "results": raw, "delta_finetuned_minus_base": delta,
              "filter_summary": table["filter_summary"]}
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Report: {report_path}")

    tables = folder / f"before_after_{split}.json"
    tables.write_text(json.dumps(table, indent=2, ensure_ascii=False), encoding="utf-8")
    counts = table["outcomes"]
    print(f"Fine-tuning fixed {counts['fixed']} and broke {counts['broken']} of {table['meta']['questions']} questions.")
    print(f"Before/after tables: {tables}")
    return table


if __name__ == "__main__":
    main()
