"""
Kør alle spørgsmål fra 'ground_truth.csv' automatisk igennem qwen3.5:4b-eksperimentet
(rag_exp_qwen4b.py), og gem resultat + precision/recall/F1 i en CSV-fil (samme format
som run_from_txt.py, bare for qwen3.5:4b i stedet for den delte model i llm.py).

Genbruger build_database fra run_pipeline.py, så databasen bygges på nøjagtig samme
grundlag som de andre eksperimenter og resultaterne er sammenlignelige.

Brug:
    python run_from_txt_qwen4b.py
"""

import csv
import time

from run_pipeline import build_database
from rag_helper import search_with_ids
from llm_4b import start_llm, ask_llm
from metrics import evaluate_query_result_ids
from ground_truth_ids import build_title_id_map, resolve_titles
from rag_exp_qwen4b import (
    rewrite_search_prompt,
    movie_assistant_prompt,
    build_context,
)

GROUND_TRUTH_PATH = "ground_truth.csv"

CSV_HEADER = [
    "id", "spørgsmål", "antal_fundet", "tid_sekunder",
    "precision", "recall", "f1", "ny_søgestreng", "svar", "note",
]


def load_ground_truth():
    """
    Læser ground_truth.csv og returnerer en liste af dicts, ét pr. spørgsmål.
    "---" i film_1..film_5 betyder "ingen film her" og bliver filtreret fra.
    Rækker med alle fem felter som "---" er bevidste negative tests (tom facit-liste).
    """
    rows = []
    with open(GROUND_TRUTH_PATH, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            titles = []
            for i in range(1, 6):
                title = row.get(f"film_{i}", "").strip()
                if title and title != "---":
                    titles.append(title)
            rows.append({
                "id": row["id"],
                "spørgsmål": row["spørgsmål"],
                "relevant_titles": titles,
                "note": row.get("note", ""),
            })
    return rows


def query_experiment_qwen4b(query, model, vector_db, relevant_id_sets=None):
    """Core logic for the qwen3.5:4b experiment (query rewrite + retrieval + movie assistant) for a single query."""
    llm_rewrite = ask_llm(
        system_prompt=rewrite_search_prompt(),
        user_input=query,
        think_effort=False,
    )
    results, movie_ids = search_with_ids(vector_db, model, llm_rewrite)
    movie_context = build_context(results)
    llm_response = ask_llm(
        system_prompt=movie_assistant_prompt(),
        user_input=query,
        llm_rewrite=llm_rewrite,
        db_output=movie_context,
    )
    result = {
        "resultater": results,
        "movie_ids": movie_ids,
        "antal_fundet": len(results),
        "svar": llm_response,
        "ny_søgestreng": llm_rewrite,
        "kontekst": movie_context,
    }
    if relevant_id_sets:
        result = evaluate_query_result_ids(result, relevant_id_sets)
    return result


def run(ground_truth, model, vector_db):
    title_map = build_title_id_map(vector_db)

    rows = []
    for item in ground_truth:
        q = item["spørgsmål"]
        relevant_id_sets = resolve_titles(title_map, item["relevant_titles"])

        start = time.time()
        result = query_experiment_qwen4b(q, model, vector_db, relevant_id_sets=relevant_id_sets)
        elapsed = time.time() - start

        metrics = result.get("metrics") or {}
        p = metrics.get("precision", "")
        r = metrics.get("recall", "")
        f1 = metrics.get("f1", "")

        print(f"[{item['id']}] {q[:60]!r} ({elapsed:.1f} sek) "
              f"P={p} R={r} F1={f1}"
              + ("  [NEGATIV TEST - ingen facit]" if not relevant_id_sets else ""))

        rows.append([
            item["id"], q, result["antal_fundet"], round(elapsed, 1),
            p, r, f1,
            result.get("ny_søgestreng", ""),
            result.get("svar", ""),
            item["note"],
        ])
    return rows


def write_results_csv(rows):
    out_path = "resultater_eksperiment_qwen4b.csv"
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADER)
        writer.writerows(rows)
    print(f"\nResultater gemt i {out_path}")


if __name__ == "__main__":
    ground_truth = load_ground_truth()
    print(f"Indlæste {len(ground_truth)} spørgsmål med facit fra '{GROUND_TRUTH_PATH}'")

    negative_tests = [r for r in ground_truth if not r["relevant_titles"]]
    if negative_tests:
        print(f"({len(negative_tests)} af dem er negative tests uden facit-film - metrics springes over for dem)")

    start_llm()

    model, vector_db = build_database()

    rows = run(ground_truth, model, vector_db)
    write_results_csv(rows)

    print("\nFærdig.")
