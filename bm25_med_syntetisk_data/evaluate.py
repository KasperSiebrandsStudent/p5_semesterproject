import argparse
import json
import os
import time
from pathlib import Path
from xml.etree import ElementTree as ET

import llm
from bm25 import BM25, create_index
from orchestrator import RECOMMEND_PROMPT, format_results
from query_builder import build_system_prompt, load_template, parse_filled_query, run_query, to_number


def score_results(results, expected_ids):
    returned_ids = [movie["id"] for _, movie in results]
    relevant = sum(movie_id in expected_ids for movie_id in returned_ids)
    return {
        "returned_ids": returned_ids,
        "relevant_hits": relevant,
        "precision_at_5": relevant / 5 if expected_ids else None,
        "passed": bool(relevant) if expected_ids else not returned_ids,
    }


def main():
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser()
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or folder / "evaluation_results.json"
    cases = json.loads((folder / "evaluation_cases.json").read_text())
    index = create_index(folder / "movies_dvb-i.xml")
    synthetic_ids = {str(value) for value in range(900000001, 900001001)}
    baseline = BM25([movie for movie in index.movies if movie["id"] not in synthetic_ids])
    template = load_template()
    system_prompt = build_system_prompt(template)
    if not args.retrieval_only:
        llm.start_llm()

    report = {
        "mode": "retrieval_only" if args.retrieval_only else "end_to_end",
        "model": None if args.retrieval_only else llm.MODEL,
        "num_predict": None if args.retrieval_only else os.environ.get("OLLAMA_NUM_PREDICT", "30000"),
        "catalogue_movies": len(index.movies),
        "baseline_movies": len(baseline.movies),
        "baseline_note": "Same BM25 code and same filled query; synthetic IDs removed before rebuilding baseline index.",
        "answer_review": "Answers are saved for manual review; retrieval pass does not validate generated answer quality.",
        "cases": [],
    }
    for case in cases:
        print(f"Running {case['id']}: {case['query']}", flush=True)
        started = time.monotonic()
        filled_xml = ""
        if args.retrieval_only:
            filled = [(template[tag], value) for tag, value in case["reference_fields"]]
            parsed = None
        else:
            filled_xml = llm.ask_llm(system_prompt=system_prompt, user_input=case["query"])
            filled = parse_filled_query(filled_xml, template, case["query"])
            parsed = bool(filled)
            if not filled:
                filled = [(template["keywords"], case["query"])]
        results = run_query(index, filled, limit=5)
        baseline_results = run_query(baseline, filled, limit=5)
        expected_ids = set(case["expected_ids"])
        schema_valid = True
        if not args.retrieval_only:
            try:
                root = ET.fromstring(filled_xml.strip())
                schema_valid = root.tag == "movieQuery" and all(node.tag in template for node in root)
            except ET.ParseError:
                schema_valid = False
        fields = [(spec.tag, value) for spec, value in filled]
        required_filters = [(tag, value) for tag, value in case["reference_fields"] if tag != "keywords"]
        filters_preserved = all(
            any(tag == actual_tag and (
                value.lower() == actual_value.lower() or
                (template[tag].get("mode") in {"min", "max", "year_min", "year_max"}
                 and to_number(value) == to_number(actual_value))
            ) for actual_tag, actual_value in fields)
            for tag, value in required_filters
        )
        record = {
            "id": case["id"],
            "query": case["query"],
            "expected_ids": case["expected_ids"],
            "filled_xml": filled_xml,
            "parsed_xml": parsed,
            "schema_valid": schema_valid,
            "required_filters_preserved": filters_preserved,
            "used_fields": fields,
            "with_synthetic": score_results(results, expected_ids),
            "without_synthetic": score_results(baseline_results, expected_ids),
            "retrieved_movies": [{"score": score, **{k: v for k, v in movie.items() if k != "text"}} for score, movie in results],
            "answer": None,
        }
        record["passed"] = record["with_synthetic"]["passed"] and schema_valid and filters_preserved
        # Gem søgningen før det sidste LLM-kald, så delresultater bevares.
        report["cases"].append(record)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        if not args.retrieval_only:
            record["answer"] = llm.ask_llm(
                system_prompt=RECOMMEND_PROMPT,
                user_input=case["query"],
                db_output=format_results(results),
            )
        record["seconds"] = round(time.monotonic() - started, 2)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(f"Retrieval passed: {record['with_synthetic']['passed']}", flush=True)
    report["retrieval_passed"] = sum(case["with_synthetic"]["passed"] for case in report["cases"])
    report["checks_passed"] = sum(case["passed"] for case in report["cases"])
    report["total_cases"] = len(cases)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(f"Saved {output}: {report['retrieval_passed']}/{len(cases)} retrieval cases passed.")


if __name__ == "__main__":
    main()
