"""Read the hand labels back from a benchmark CSV.

    python -m eval.benchmark.labels eval/results/benchmark_<time>.csv

After a run, open the CSV, and for the answers you check fill in:
    human_label       correct, partial or wrong
    faithfulness_label  supported, unsupported or not_applicable (review all factual claims)
    faithfulness_notes  unsupported claim and evidence or reason not applicable
    failure_category  why it failed, in your own short words (synonym, title, language, metadata ...)

This prints and saves (next to the CSV, as _labels.json):
    per variant  how many answers are correct / partial / wrong, and the failure categories
    agreement    how well each automatic similarity score separates the correct answers
                 from the rest (ROC AUC: 1.0 perfectly, 0.5 no better than guessing).
                 This says whether "mean semantic similarity" can stand in for fact checking.
"""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from eval.metrics import roc_auc

LABELS = ("correct", "partial", "wrong")
SIMILARITIES = ("expected_answer_similarity", "question_answer_similarity", "answer_programmes_similarity")


def number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def summarize_labels(rows):
    """The labelled rows (dicts from the CSV) as label counts and agreement with the similarity scores."""
    labelled = [row for row in rows if (row.get("human_label") or "").strip().casefold() in LABELS]
    per_variant = defaultdict(list)
    for row in labelled:
        per_variant[row["variant"]].append(row)

    variants = []
    for variant, members in sorted(per_variant.items()):
        labels = Counter(row["human_label"].strip().casefold() for row in members)
        variants.append({
            "variant": variant, "labelled": len(members),
            **{label: labels[label] for label in LABELS},
            "correct_share": round(labels["correct"] / len(members), 4),
            "failure_categories": dict(Counter(row["failure_category"].strip().casefold()
                                               for row in members if (row.get("failure_category") or "").strip())),
        })

    faithful_rows = [row for row in rows if (row.get("faithfulness_label") or "").strip().casefold()
                     in ("supported", "unsupported", "not_applicable")]
    for result in variants:
        members = [row for row in faithful_rows if row.get("variant") == result["variant"]]
        counts = Counter(row["faithfulness_label"].strip().casefold() for row in members)
        assessed = counts["supported"] + counts["unsupported"]
        result["faithfulness"] = {**{key: counts[key] for key in ("supported", "unsupported", "not_applicable")},
                                  "assessed": assessed,
                                  "supported_share": round(counts["supported"] / assessed, 4) if assessed else None}
        result["answer_error_rate"] = round((result["partial"] + result["wrong"]) / result["labelled"], 4)
    # Include variants with only faithfulness labels.
    for variant in sorted({row.get("variant") for row in faithful_rows} - set(per_variant)):
        members = [row for row in faithful_rows if row.get("variant") == variant]
        counts = Counter(row["faithfulness_label"].strip().casefold() for row in members)
        assessed = counts["supported"] + counts["unsupported"]
        variants.append({"variant": variant, "labelled": 0, "faithfulness": {
            **{key: counts[key] for key in ("supported", "unsupported", "not_applicable")},
            "assessed": assessed, "supported_share": round(counts["supported"] / assessed, 4) if assessed else None}})

    agreement = {}
    for key in SIMILARITIES:
        pairs = [(number(row.get(key)), row["human_label"].strip().casefold() == "correct") for row in labelled]
        pairs = [(value, correct) for value, correct in pairs if value is not None]
        auc = roc_auc([value for value, _ in pairs], [correct for _, correct in pairs])
        agreement[key] = {"pairs": len(pairs), "roc_auc": None if auc is None else round(auc, 4)}
    faithfulness_agreement = {}
    for variant in sorted({row.get("variant") for row in faithful_rows}):
        members = [row for row in faithful_rows if row.get("variant") == variant and
                   row["faithfulness_label"].strip().casefold() in ("supported", "unsupported")]
        pairs = [(number(row.get("answer_programmes_similarity")),
                  row["faithfulness_label"].strip().casefold() == "supported") for row in members]
        pairs = [(value, supported) for value, supported in pairs if value is not None]
        auc = roc_auc([value for value, _ in pairs], [supported for _, supported in pairs])
        faithfulness_agreement[variant] = {"pairs": len(pairs), "roc_auc": None if auc is None else round(auc, 4)}
    return {"labelled": len(labelled), "faithfulness_labelled": len(faithful_rows), "variants": variants,
            "agreement": agreement, "faithfulness_agreement": faithfulness_agreement}


def main():
    parser = argparse.ArgumentParser(prog="python -m eval.benchmark.labels", description=__doc__.splitlines()[0])
    parser.add_argument("csv", help="a benchmark CSV with human_label filled in")
    path = Path(parser.parse_args().csv)
    with path.open(newline="", encoding="utf-8-sig") as stream:
        result = summarize_labels(list(csv.DictReader(stream)))
    if not result["labelled"] and not result["faithfulness_labelled"]:
        raise SystemExit(f"No row in {path} has human_label set to one of {LABELS}.")

    for row in result["variants"]:
        if row["labelled"]:
            print(f"{row['variant']}: {row['labelled']} labelled, {row['correct_share']:.0%} correct "
                  f"({row['correct']} correct, {row['partial']} partial, {row['wrong']} wrong)")
        print(f"    faithfulness: {row['faithfulness']}")
        for category, count in sorted(row.get("failure_categories", {}).items(), key=lambda item: -item[1]):
            print(f"    {category}: {count}")
    for key, value in result["agreement"].items():
        if value["roc_auc"] is not None:
            print(f"{key}: ROC AUC {value['roc_auc']:.2f} over {value['pairs']} answers")
    output = path.with_name(path.stem + "_labels.json")
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved: {output}")


if __name__ == "__main__":
    main()
