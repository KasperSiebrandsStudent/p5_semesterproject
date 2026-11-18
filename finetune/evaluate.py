"""Measure the router on the test set: the base model, the trained one, local or on the server.

    python -m finetune.evaluate --ollama functiongemma:latest        # the untrained base on the cluster
    python -m finetune.evaluate --transformers                      # the trained model on cluster CUDA
    python -m finetune.evaluate --local finetune/output/merged       # the trained model before sync

--ollama asks the model with the chat's tool schema and prompt. Routes are
scored from the model's tool call without heuristic corrections.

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
    """Call an Ollama model and parse its tool call without route corrections."""

    def __init__(self, model):
        from models.decision import DecisionModel

        self.router = DecisionModel(model=model, fallback=False)

    def __call__(self, question):
        return parse_call(self.router._generate(question))


class TransformersServiceRouter:
    """Call the merged HF checkpoint on the cluster's CUDA service."""

    def __init__(self, model, host):
        import requests

        self.model = model
        self.host = host.rstrip("/")
        self.requests = requests

    def __call__(self, question):
        from finetune.common import FINETUNED_PROMPT

        response = self.requests.post(
            f"{self.host}/api/chat",
            json={
                "model": self.model,
                "messages": [
                    {"role": "developer", "content": FINETUNED_PROMPT},
                    {"role": "user", "content": question},
                ],
                "tools": TOOLS,
                "options": {"temperature": 0, "num_predict": 96},
            },
            timeout=180,
        )
        response.raise_for_status()
        message = response.json().get("message", {})
        calls = message.get("tool_calls") or []
        if calls:
            call = calls[0]["function"]
            return {"name": call["name"], "arguments": call.get("arguments") or {}}
        return parse_call(message.get("content", ""))


class LocalRouter:
    """The merged model in finetune/output/merged, with transformers."""

    def __init__(self, model_dir):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        from finetune.train import pick_device

        self.torch = torch
        self.device, dtype = pick_device(torch)
        self.tokenizer = AutoTokenizer.from_pretrained(model_dir)
        # Decoder-only generation needs left padding so every row's prompt end
        # is aligned when a batch contains different length questions.
        self.tokenizer.padding_side = "left"
        if self.tokenizer.pad_token_id is None:
            self.tokenizer.pad_token = self.tokenizer.eos_token
        # Match training's eager attention path; the default fused path can
        # crash on some Windows CUDA/cuDNN combinations during generation.
        self.model = AutoModelForCausalLM.from_pretrained(
            model_dir, torch_dtype=dtype, attn_implementation="eager",
        ).to(self.device).eval()

    def batch(self, questions):
        from finetune.common import messages

        prompts = [self.tokenizer.apply_chat_template(messages(question), tools=TOOLS, tokenize=False,
                                                     add_generation_prompt=True)
                   for question in questions]
        ids = self.tokenizer(prompts, add_special_tokens=False, padding=True, return_tensors="pt").to(self.device)
        with self.torch.no_grad():
            out = self.model.generate(**ids, max_new_tokens=96, do_sample=False)
        prompt_width = ids["input_ids"].shape[1]
        return [parse_call(self.tokenizer.decode(row[prompt_width:], skip_special_tokens=False)) for row in out]


def main():
    parser = argparse.ArgumentParser(description="Score the router on the test set.")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--ollama", help="a model on the Ollama server, usually the untrained base")
    where.add_argument("--local", help="a merged model directory, run with transformers")
    where.add_argument("--transformers", action="store_true",
                       help="the fine-tuned model on the cluster CUDA Transformers service")
    parser.add_argument("--split", default="test", choices=["train", "val", "test"])
    parser.add_argument("--limit", type=int, help="only the first N examples")
    parser.add_argument("--batch-size", type=int, default=8,
                        help="questions generated together for --local (default: 8)")
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")

    config = load_config()
    rows = read_jsonl(path(config["data_dir"]) / f"{args.split}.jsonl")[:args.limit]
    from config import load_yaml

    use_transformers = args.transformers or (
        not args.local and not args.ollama and load_yaml("decision.yaml").get("backend") == "transformers"
    )
    if args.local:
        router, name = LocalRouter(args.local), "local-" + path(args.local).name
    elif use_transformers:
        router_model = config["router_model"]
        host = load_yaml("decision.yaml").get("transformer_host", "http://127.0.0.1:11435")
        router, name = TransformersServiceRouter(router_model, host), router_model
    else:
        model = args.ollama or "functiongemma:latest"
        router, name = OllamaRouter(model), model

    totals = defaultdict(lambda: defaultdict(float))
    failures, started = [], time.time()
    from tqdm import tqdm

    batch_size = args.batch_size if args.local else 1
    progress = tqdm(total=len(rows), desc=name, unit="question", dynamic_ncols=True)
    for start in range(0, len(rows), batch_size):
        chunk = rows[start:start + batch_size]
        if args.local:
            outputs = router.batch([row["question"] for row in chunk])
        else:
            outputs = [router(row["question"]) for row in chunk]
        for row, got in zip(chunk, outputs):
            result = score(row["call"], got)
            for group in ("all", f"kind:{row['kind']}", f"language:{row['language']}"):
                totals[group]["n"] += 1
                for key, value in result.items():
                    totals[group][key] += float(value)
            if not result["exact"]:
                failures.append({"question": row["question"], "expected": row["call"], "got": got})
        progress.update(len(chunk))
        progress.set_postfix(exact=f"{totals['all']['exact'] / progress.n:.1%}")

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
