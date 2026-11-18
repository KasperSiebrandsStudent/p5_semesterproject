"""Measure the router on the test set: the base model, the trained one, local or on the server.

    python -m finetune.evaluate --ollama functiongemma:latest        # the untrained base on the cluster
    python -m finetune.evaluate --ollama functiongemma-p5:latest     # the trained model on the cluster
    python -m finetune.evaluate --local finetune/output/merged       # the trained model, before sync
    python -m finetune.evaluate --ollama functiongemma-p5:latest --rules   # with the chat's rules after the model

--ollama asks the model exactly as the chat does (models/decision.py), so the
number is what the chat gets. --rules also runs the chat's rules after the
model (rating, cast, title, source), to see how much they still add.

Scores, overall and per kind and language:
    tool      the right tool (search_db or llm_answer)
    exact     the right tool and exactly the right arguments
    field F1  the arguments as (field, value) pairs, partly right counts
    parsed    the output was a call at all
The report is saved in finetune/output/eval_<model>.json.
"""

import argparse
import json
import re
import time
from collections import defaultdict

from finetune.common import TOOLS, load_config, normalise, parse_call, path, read_jsonl


def pairs(call):
    if not call:
        return set()
    return {(field, normalise(value)) for field, value in (call.get("arguments") or {}).items()}


def score(expected, got):
    if got is None:  # no call at all scores nothing, also where no arguments were expected
        return {"parsed": False, "tool": False, "exact": False, "f1": 0.0}
    exp, out = pairs(expected), pairs(got)
    right_tool = got["name"] == expected["name"]
    hit = len(exp & out)
    precision = hit / len(out) if out else float(not exp)
    recall = hit / len(exp) if exp else float(not out)
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return {"parsed": got is not None, "tool": right_tool, "exact": right_tool and exp == out, "f1": f1}


class OllamaRouter:
    """The router of the chat, with or without the rules after the model."""

    def __init__(self, model, rules):
        from models.decision import DecisionModel

        self.router = DecisionModel(model=model, fallback=False)
        self.rules = rules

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
    """The merged model in finetune/output/merged, with transformers."""

    def __init__(self, model_dir):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        from finetune.train import pick_device

        self.torch = torch
        self.device, dtype = pick_device(torch)
        self.tokenizer = AutoTokenizer.from_pretrained(model_dir)
        self.model = AutoModelForCausalLM.from_pretrained(model_dir, torch_dtype=dtype).to(self.device).eval()

    def __call__(self, question):
        from finetune.common import messages

        prompt = self.tokenizer.apply_chat_template(messages(question), tools=TOOLS, tokenize=False,
                                                    add_generation_prompt=True)
        ids = self.tokenizer(prompt, add_special_tokens=False, return_tensors="pt").to(self.device)
        with self.torch.no_grad():
            out = self.model.generate(**ids, max_new_tokens=96, do_sample=False)
        text = self.tokenizer.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=False)
        return parse_call(text)


def main():
    parser = argparse.ArgumentParser(description="Score the router on the test set.")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--ollama", help="a model on the Ollama server (default: the trained one in config.yaml)")
    where.add_argument("--local", help="a merged model directory, run with transformers")
    parser.add_argument("--split", default="test", choices=["train", "val", "test"])
    parser.add_argument("--limit", type=int, help="only the first N examples")
    parser.add_argument("--rules", action="store_true", help="with --ollama: also run the chat's rules")
    args = parser.parse_args()

    config = load_config()
    rows = read_jsonl(path(config["data_dir"]) / f"{args.split}.jsonl")[:args.limit]
    if args.local:
        router, name = LocalRouter(args.local), "local-" + path(args.local).name
    else:
        model = args.ollama or config["ollama_model"]
        router, name = OllamaRouter(model, args.rules), model + ("+rules" if args.rules else "")

    totals = defaultdict(lambda: defaultdict(float))
    failures, started = [], time.time()
    from tqdm import tqdm

    progress = tqdm(rows, desc=name, unit="question", dynamic_ncols=True)
    for i, row in enumerate(progress, start=1):
        got = router(row["question"])
        result = score(row["call"], got)
        for group in ("all", f"kind:{row['kind']}", f"language:{row['language']}"):
            totals[group]["n"] += 1
            for key, value in result.items():
                totals[group][key] += float(value)
        if not result["exact"]:
            failures.append({"question": row["question"], "expected": row["call"], "got": got})
        progress.set_postfix(exact=f"{totals['all']['exact'] / i:.1%}")

    print(f"\n{name} on {args.split} ({len(rows)} examples, {time.time() - started:.0f}s)")
    print(f"{'':22} {'n':>5} {'parsed':>7} {'tool':>7} {'exact':>7} {'F1':>7}")
    report = {}
    for group in sorted(totals, key=lambda g: (g != "all", g)):
        t = totals[group]
        row = {key: t[key] / t["n"] for key in ("parsed", "tool", "exact", "f1")}
        report[group] = dict(row, n=int(t["n"]))
        print(f"{group:22} {int(t['n']):>5} {row['parsed']:>7.1%} {row['tool']:>7.1%} "
              f"{row['exact']:>7.1%} {row['f1']:>7.1%}")

    output = path(config["output_dir"]) / f"eval_{re.sub(r'[^A-Za-z0-9.+-]', '_', name)}_{args.split}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"model": name, "split": args.split, "scores": report,
                                  "failures": failures[:200]}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nReport with the failures: {output}")


if __name__ == "__main__":
    main()
