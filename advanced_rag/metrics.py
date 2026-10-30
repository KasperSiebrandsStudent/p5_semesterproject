"""Compare bm25, hybrid and hybrid + rerank on Peter's evaluation cases, without the LLM."""

import json
from pathlib import Path

from bm25 import create_index
from dense import create_dense_index
from hybrid import Hybrid
from orchestrator import CANDIDATES
from query_builder import load_template, run_query
from rerank import create_reranker

CASES_FILE = Path(__file__).parent.parent / "bm25_med_syntetisk_data" / "evaluation_cases.json"
OUTPUT_FILE = Path(__file__).parent / "metrics_results.json"
K = 5


def score(results, expected_ids):
    returned = [movie["id"] for _, movie in results]
    hits = [movie_id in expected_ids for movie_id in returned]
    # reciprocal rank: 1 if the first result is relevant, 1/2 if it is the second and so on
    first = hits.index(True) + 1 if True in hits else None
    return {
        "returned_ids": returned,
        "precision_at_5": sum(hits) / K,
        "reciprocal_rank": 1 / first if first else 0.0,
    }


def main():
    cases = json.loads(CASES_FILE.read_text())
    bm25_index = create_index(Path(__file__).parent.parent / "data" / "advanced_rag" / "movies_dvb-i.xml")
    hybrid_index = Hybrid(bm25_index, create_dense_index(bm25_index.movies))
    reranker = create_reranker()
    template = load_template()

    report = []
    for case in cases:
        if any(tag not in template for tag, _ in case["reference_fields"]):
            print(f"Skipping {case['id']}, the template has no field for it.")
            continue

        expected_ids = set(case["expected_ids"])
        # fields: the filled template from the case, as if the llm got it right
        # raw: the whole request as search text and no filters, so the search has to do all the work
        queries = {
            "fields": [(template[tag], value) for tag, value in case["reference_fields"]],
            "raw": [(template["keywords"], case["query"])],
        }

        for mode, filled in queries.items():
            candidates = run_query(hybrid_index, filled, limit=CANDIDATES)
            setups = {
                "bm25": run_query(bm25_index, filled, limit=K),
                "hybrid": candidates[:K],
                "hybrid_rerank": reranker.rerank(case["query"], candidates, limit=K),
            }
            for setup, results in setups.items():
                result = score(results, expected_ids)
                report.append({"case": case["id"], "mode": mode, "setup": setup, **result})
                print(f"{case['id']:18} {mode:6} {setup:14} "
                      f"P@5 {result['precision_at_5']:.2f}  RR {result['reciprocal_rank']:.2f}")

    print("\nAverage over the cases:")
    for mode in ("fields", "raw"):
        for setup in ("bm25", "hybrid", "hybrid_rerank"):
            rows = [row for row in report if row["mode"] == mode and row["setup"] == setup]
            precision = sum(row["precision_at_5"] for row in rows) / len(rows)
            mrr = sum(row["reciprocal_rank"] for row in rows) / len(rows)
            print(f"{mode:6} {setup:14} P@5 {precision:.2f}  MRR {mrr:.2f}")

    OUTPUT_FILE.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\nSaved {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
