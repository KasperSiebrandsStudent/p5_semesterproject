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
    failures, pairs, started = [], [], time.time()
    from tqdm import tqdm

    progress = tqdm(rows, desc=name, unit="question", dynamic_ncols=True)
    for i, row in enumerate(progress, start=1):
        got = router(row["question"])
        result = score(row["call"], got)
        pairs.append((row["call"], got))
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
            "seconds": round(time.time() - started, 1), "failures": failures[:200]}


def main():
    parser = argparse.ArgumentParser(description="Score the router on the test set.")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--ollama", help="a model on the Ollama server (default: the trained model from decision.yaml)")
    where.add_argument("--local", help="a trained adapter directory, run with Transformers")
    parser.add_argument("--split", default="test", choices=["train", "val", "test"])
    parser.add_argument("--limit", type=int, help="first N examples; with --cases, first N bilingual pairs")
    parser.add_argument("--rules", action="store_true", help="with --ollama: also run the chat's rules")
    parser.add_argument("--cases", help="paired audit JSON: compare raw output and production rules in one call")
    parser.add_argument("--repeats", type=int, default=1, help="paired audit repetitions")
    parser.add_argument("--warmup", type=int, default=1, help="paired audit warm-up calls, excluded from scores")
    parser.add_argument("--output", help="paired audit report path (must not already exist)")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if args.local and args.rules:
        parser.error("--rules requires an Ollama model")

    if args.cases:
        if args.local or args.rules:
            parser.error("--cases uses the installed Ollama model and always measures both raw and rules")
        from finetune.router_audit import run_audit
        run_audit(args.cases, args.ollama or load_yaml("decision.yaml")["model"],
                  args.output, args.repeats, args.limit, args.warmup)
        return
    if args.output or args.repeats != 1 or args.warmup != 1:
        parser.error("--output, --repeats and --warmup require --cases")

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
