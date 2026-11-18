"""Compare the old base router with the fine-tuned router on one split.

Examples (run manually after sync or with the local merged model):
    python -m finetune.benchmark
    python -m finetune.benchmark --finetuned-model transformers:functiongemma-p5:latest
    python -m finetune.benchmark --limit 50 --batch-size 8

The default compares the cluster's original FunctionGemma with the merged
fine-tune on the CUDA Transformers service. Both receive the same prompt and
tool schema; no routing heuristics or post-processing are applied.
"""

import argparse
import json
import time
from collections import defaultdict

from finetune.common import load_config, path, read_jsonl
from finetune.evaluate import LocalRouter, OllamaRouter, TransformersServiceRouter, score


def make_router(spec):
    kind, separator, target = spec.partition(":")
    if not separator or not target:
        raise ValueError(f"Model must be local:<path>, ollama:<name>, or transformers:<name>, got {spec!r}")
    if kind == "local":
        return LocalRouter(target), True
    if kind == "ollama":
        return OllamaRouter(target), False
    if kind == "transformers":
        from config import load_yaml

        host = load_yaml("decision.yaml").get("transformer_host", "http://127.0.0.1:11435")
        return TransformersServiceRouter(target, host), False
    raise ValueError(f"Unknown model type {kind!r}; use local, ollama, or transformers")


def evaluate(label, spec, rows, batch_size):
    router, is_local = make_router(spec)
    totals = defaultdict(lambda: defaultdict(float))
    failures = []
    started = time.time()
    from tqdm import tqdm

    size = batch_size if is_local else 1
    progress = tqdm(total=len(rows), desc=label, unit="question", dynamic_ncols=True)
    for start in range(0, len(rows), size):
        chunk = rows[start:start + size]
        if is_local:
            outputs = router.batch([row["question"] for row in chunk])
        else:
            outputs = [router(row["question"]) for row in chunk]
        for row, got in zip(chunk, outputs):
            result = score(row["call"], got)
            for key, value in result.items():
                totals[key] += float(value)
            if not result["exact"]:
                failures.append({"question": row["question"], "expected": row["call"], "got": got})
        progress.update(len(chunk))
        progress.set_postfix(exact=f"{totals['exact'] / progress.n:.1%}")
    progress.close()

    n = len(rows)
    metrics = {key: totals[key] / n for key in ("parsed", "tool", "exact", "f1")}
    metrics["n"] = n
    metrics["seconds"] = round(time.time() - started, 1)
    return {"model": spec, "metrics": metrics, "failures": failures[:200]}


def main():
    config = load_config()
    parser = argparse.ArgumentParser(description="Compare base and fine-tuned FunctionGemma routers.")
    parser.add_argument("--base-model", default="ollama:functiongemma:latest",
                        help="old baseline as ollama:<name> or local:<path>")
    parser.add_argument("--finetuned-model", default="transformers:functiongemma-p5:latest",
                        help="fine-tuned model as transformers:<name>, ollama:<name> or local:<path>")
    parser.add_argument("--split", default="test", choices=("train", "val", "test"))
    parser.add_argument("--limit", type=int, help="only the first N examples")
    parser.add_argument("--batch-size", type=int, default=8,
                        help="batch size for local model inference (default: 8)")
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")

    rows = read_jsonl(path(config["data_dir"]) / f"{args.split}.jsonl")[:args.limit]
    results = {
        "base": evaluate("base", args.base_model, rows, args.batch_size),
        "finetuned": evaluate("finetuned", args.finetuned_model, rows, args.batch_size),
    }
    metrics = {name: result["metrics"] for name, result in results.items()}
    results["delta_finetuned_minus_base"] = {
        key: round(metrics["finetuned"][key] - metrics["base"][key], 6)
        for key in ("parsed", "tool", "exact", "f1")
    }

    print(f"\n{args.split} comparison ({len(rows)} examples)")
    print(f"{'model':18} {'parsed':>8} {'tool':>8} {'exact':>8} {'F1':>8} {'seconds':>9}")
    for name in ("base", "finetuned"):
        m = metrics[name]
        print(f"{name:18} {m['parsed']:>7.1%} {m['tool']:>7.1%} {m['exact']:>7.1%} "
              f"{m['f1']:>7.1%} {m['seconds']:>9.1f}")
    delta = results["delta_finetuned_minus_base"]
    print(f"{'fine-tuned delta':18} {'':8} {'':8} {delta['exact']:>+7.1%} {delta['f1']:>+7.1%}")

    output = path(config["output_dir"]) / f"benchmark_{args.split}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"split": args.split, "results": results}, indent=2,
                                 ensure_ascii=False), encoding="utf-8")
    print(f"\nReport with failures: {output}")


if __name__ == "__main__":
    main()
