"""Compare the baseline and fine-tuned FunctionGemma models on the same questions."""

import argparse
import json

from config import load_yaml
from finetune.common import load_config, path, read_jsonl
from finetune.evaluate import LocalRouter, OllamaRouter, evaluate


def main():
    decision = load_yaml("decision.yaml")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-model", default=decision["fallback_model"], help="baseline Ollama model")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--finetuned-model", default=decision["model"], help="trained Ollama model")
    target.add_argument("--local", help="trained local adapter directory")
    parser.add_argument("--split", default="test", choices=("train", "val", "test"))
    parser.add_argument("--limit", type=int, help="only the first N examples")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")

    config = load_config()
    rows = read_jsonl(path(config["data_dir"]) / f"{args.split}.jsonl")[:args.limit]
    if not rows:
        parser.error("the selected dataset has no examples")

    base = OllamaRouter(args.base_model, training_prompt=True)
    trained = LocalRouter(args.local) if args.local else OllamaRouter(args.finetuned_model, training_prompt=True)
    results = {
        "base": evaluate(base, args.base_model, rows),
        "finetuned": evaluate(trained, args.local or args.finetuned_model, rows),
    }
    metrics = ("parsed", "tool", "exact", "f1")
    base_scores = results["base"]["scores"]["all"]
    trained_scores = results["finetuned"]["scores"]["all"]
    delta = {key: trained_scores[key] - base_scores[key] for key in metrics}

    print(f"\n{args.split} comparison ({len(rows)} examples)")
    print(f"{'model':14} {'parsed':>8} {'tool':>8} {'exact':>8} {'F1':>8}")
    for label, scores in (("base", base_scores), ("fine-tuned", trained_scores), ("change", delta)):
        percent = "+8.1%" if label == "change" else "8.1%"
        print(f"{label:14} " + " ".join(format(scores[key], percent) for key in metrics))

    output = path(config["output_dir"]) / f"benchmark_{args.split}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {"split": args.split, "results": results, "delta_finetuned_minus_base": delta}
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Report: {output}")


if __name__ == "__main__":
    main()
