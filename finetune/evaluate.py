"""Score FunctionGemma tool calls against a dataset split."""

import argparse
import json
import re
import time
from collections import defaultdict
from pathlib import Path

from config import load_yaml

from eval.metrics import route_score, tool_confusion
from finetune.common import FINETUNED_PROMPT, load_config, messages, parse_call, path, read_jsonl
from finetune.train import pick_device, render


def score(expected, got):
    """The routing score shared with eval/metrics.py."""
    return route_score(expected, got)


class OllamaRouter:
    """The router of the chat, with or without the rules after the model."""

    def __init__(self, model, rules=False, *, training_prompt=False):
        from models.decision import DecisionModel

        self.router = DecisionModel(model=model, fallback=False)
        self.rules = rules
        if training_prompt:
            self.router.system_prompt = FINETUNED_PROMPT

    def __call__(self, question):
        if self.rules:
            route = self.router.route(question)
            if route["tool"] != "search_db":
                return {"name": route["tool"], "arguments": {}}
            arguments = dict(route.get("filters") or {})
            if route.get("query"):
                arguments["query"] = route["query"]
            return {"name": "search_db", "arguments": arguments}
        return parse_call(self.router._generate(question))

    @property
    def timing(self):
        """Time to first token etc. of the last question (eval/tracing.py ollama_timing)."""
        return getattr(self.router, "last_timing", None) or {}


class LocalRouter:
    """Run a local adapter or merged checkpoint with Transformers."""

    def __init__(self, model_dir):
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.torch = torch
        self.device, dtype = pick_device(torch)
        config = load_config()
        is_adapter = (Path(model_dir) / "adapter_config.json").is_file()
        source = config["base_model"] if is_adapter else model_dir
        revision = config["base_revision"] if is_adapter else None
        self.tokenizer = AutoTokenizer.from_pretrained(source, revision=revision)
        model = AutoModelForCausalLM.from_pretrained(source, revision=revision, dtype=dtype,
                                                    attn_implementation="eager")
        if is_adapter:
            model = PeftModel.from_pretrained(model, model_dir)
        self.model = model.to(self.device).eval()

    def __call__(self, question):
        prompt = render(self.tokenizer, messages(question), generation_prompt=True)
        ids = self.tokenizer(prompt, add_special_tokens=False, return_tensors="pt").to(self.device)
        with self.torch.no_grad():
            out = self.model.generate(**ids, max_new_tokens=96, do_sample=False)
        text = self.tokenizer.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=False)
        return parse_call(text)


def evaluate(router, name, rows):
    totals = defaultdict(lambda: defaultdict(float))
    failures, pairs, answers, started = [], [], [], time.time()
    ttfts = []  # the router's time to first token per question, when the router reports it
    from tqdm import tqdm

    progress = tqdm(rows, desc=name, unit="question", dynamic_ncols=True)
    for i, row in enumerate(progress, start=1):
        asked = time.perf_counter()
        got = router(row["question"])
        seconds = time.perf_counter() - asked
        ttft = (getattr(router, "timing", None) or {}).get("ttft_seconds")
        if ttft is not None:
            ttfts.append(ttft)
        result = score(row["call"], got)
        pairs.append((row["call"], got))
        # every question with its call and score, for the before/after report (finetune/benchmark.py)
        answers.append({"question": row["question"], "kind": row["kind"], "language": row["language"],
                        "expected": row["call"], "got": got, "seconds": round(seconds, 4), "ttft_seconds": ttft,
                        **result})
        for group in ("all", f"kind:{row['kind']}", f"language:{row['language']}"):
            totals[group]["n"] += 1
            for key, value in result.items():
                totals[group][key] += float(value)
        if not result["exact"]:
            failures.append({"question": row["question"], "expected": row["call"], "got": got})
        progress.set_postfix(exact=f"{totals['all']['exact'] / i:.1%}")

    report = {}
    for group in sorted(totals, key=lambda g: (g != "all", g)):
        t = totals[group]
        row = {key: t[key] / t["n"] for key in ("parsed", "tool", "exact", "precision", "recall", "f1")}
        report[group] = dict(row, n=int(t["n"]))
    # which tool it chose for each expected tool, over every question (None: no call)
    confusion = [{"expected": expected, "got": got, "count": count}
                 for (expected, got), count in sorted(tool_confusion(pairs).items(), key=str)]
    return {"model": name, "scores": report, "confusion": confusion,
            "seconds": round(time.time() - started, 1), "ttft_seconds": time_spread(ttfts),
            "failures": failures[:200], "answers": answers}


def time_spread(values):
    """Mean, median and p95 of a list of seconds (None when empty)."""
    if not values:
        return None
    ordered = sorted(values)
    return {"mean": round(sum(ordered) / len(ordered), 4), "median": round(ordered[len(ordered) // 2], 4),
            "p95": round(ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))], 4), "n": len(ordered)}


def main():
    parser = argparse.ArgumentParser(description="Score the router on the test set.")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--ollama", help="a model on the Ollama server (default: the trained model from decision.yaml)")
    where.add_argument("--local", help="a trained adapter directory, run with Transformers")
    parser.add_argument("--split", default="test", choices=["train", "val", "test"])
    parser.add_argument("--limit", type=int, help="only the first N examples")
    parser.add_argument("--rules", action="store_true", help="with --ollama: also run the chat's rules")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if args.local and args.rules:
        parser.error("--rules requires an Ollama model")

    config = load_config()
    rows = read_jsonl(path(config["data_dir"]) / f"{args.split}.jsonl")[:args.limit]
    if not rows:
        parser.error("the selected dataset has no examples")
    if args.local:
        router, name = LocalRouter(args.local), "local-" + path(args.local).name
    else:
        model = args.ollama or load_yaml("decision.yaml")["model"]
        router, name = OllamaRouter(model, args.rules), model + ("+rules" if args.rules else "")

    result = evaluate(router, name, rows)
    print(f"\n{name} on {args.split} ({len(rows)} examples, {result['seconds']:.1f}s)")
    print(f"{'':22} {'n':>5} {'parsed':>7} {'tool':>7} {'exact':>7} {'prec':>7} {'recall':>7} {'F1':>7}")
    for group, row in result["scores"].items():
        print(f"{group:22} {row['n']:>5} {row['parsed']:>7.1%} {row['tool']:>7.1%} "
              f"{row['exact']:>7.1%} {row['precision']:>7.1%} {row['recall']:>7.1%} {row['f1']:>7.1%}")

    output = path(config["output_dir"]) / f"eval_{re.sub(r'[^A-Za-z0-9.+-]', '_', name)}_{args.split}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    result["split"] = args.split
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nReport with the failures: {output}")


if __name__ == "__main__":
    main()
