"""
Query understanding and routing on the PSM catalogue: is the request sent to
the right tool, and does the search get the right filters?

Runs the cases in eval/routing_cases.py through DecisionModel.route() and
counts how many get the right tool, and how many get exactly the right
filters. The model is FunctionGemma unless another Ollama model is given, so
the same cases can be run with the LLM as router, or with the rules alone, for
the comparison:

    python -m eval.routing_eval
    python -m eval.routing_eval gpt-oss:20b
    python -m eval.routing_eval rules

Run from the repo root with CATALOG_FORMAT=psm-jsonl, on the school net or VPN.
Results are saved in eval/results/.
"""

import json
import sys
import time
from pathlib import Path

from data.catalogs import catalog_format
from eval.routing_cases import CASES
from models.decision import FUNCTIONGEMMA_MODEL, DecisionModel
from models.query_builder import load_template
from models.tool import SEARCH_DB

RESULTS_DIR = Path("eval", "results")


def run(model):
    # gpt-oss needs more tokens and low thinking, like in eval/benchmark.py
    if model == "rules":
        # no model: the router always answers llm_answer, so only the rules
        # decide the tool and the filters
        router = DecisionModel.__new__(DecisionModel)
        router.template = load_template()
        router._generate = lambda query: "call:llm_answer{}"
    elif model == FUNCTIONGEMMA_MODEL:
        router = DecisionModel(model=model)
    else:
        router = DecisionModel(model=model, num_predict=512, think="low")

    rows = []
    for case in CASES:
        start = time.perf_counter()
        route = router.route(case["query"])
        seconds = time.perf_counter() - start

        tool_ok = route["tool"] == case["tool"]
        filters_ok = tool_ok
        if tool_ok and case["tool"] == SEARCH_DB:
            filters_ok = route["filters"] == case["filters"]

        rows.append({
            "query": case["query"],
            "expected_tool": case["tool"],
            "tool": route["tool"],
            "expected_filters": case.get("filters"),
            "filters": route.get("filters"),
            "search_text": route.get("query"),
            "tool_ok": tool_ok,
            "filters_ok": filters_ok,
            "seconds": round(seconds, 3),
        })
        mark = "ok " if filters_ok else "ERR"
        print(f"{mark} {seconds:5.2f}s  {case['query']}  ->  {route}")
    return rows


def main():
    if catalog_format() != "psm-jsonl":
        raise SystemExit("Set CATALOG_FORMAT=psm-jsonl in .env first")

    model = sys.argv[1] if len(sys.argv) > 1 else FUNCTIONGEMMA_MODEL
    rows = run(model)

    n = len(rows)
    tool_ok = sum(row["tool_ok"] for row in rows)
    filters_ok = sum(row["filters_ok"] for row in rows)
    mean_time = sum(row["seconds"] for row in rows) / n
    print()
    print(f"Model:            {model}")
    print(f"Right tool:       {tool_ok}/{n}")
    print(f"Right tool and filters: {filters_ok}/{n}")
    print(f"Mean time:        {mean_time:.2f}s")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    name = model.replace(":", "_").replace("/", "_")
    path = RESULTS_DIR / f"routing_{name}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    summary = {"model": model, "cases": n, "tool_ok": tool_ok, "filters_ok": filters_ok,
               "mean_seconds": round(mean_time, 3), "rows": rows}
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"(results: {path})")


if __name__ == "__main__":
    main()
