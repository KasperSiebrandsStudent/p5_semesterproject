"""
Kør alle spørgsmål fra 'ground_truth.csv' automatisk igennem et eller flere
eksperimenter, og gem resultat + precision/recall/F1 i én CSV-fil pr.
eksperiment.

ground_truth.csv indeholder BÅDE spørgsmål og facit (film_1..film_5), så
denne fil erstatter questions.txt som kilde til testspørgsmål.

Genbruger byggestenene fra run_pipeline.py (build_database og
query_experiment_1/2/3) - databasen og LLM'en startes kun ÉN gang, så alle
eksperimenter kører på nøjagtig samme grundlag og er sammenlignelige.

Brug:
    python run_from_txt.py          # kører eksperiment 1, 2 og 3 på alle spørgsmål
    python run_from_txt.py 1        # kører kun eksperiment 1
    python run_from_txt.py 2        # kører kun eksperiment 2
    python run_from_txt.py 3        # kører kun eksperiment 3
"""

import csv
import sys
import time

from llm import start_llm
from run_pipeline import (
    build_database,
    query_experiment_1,
    query_experiment_2,
    query_experiment_3,
)

GROUND_TRUTH_PATH = "ground_truth.csv"

RUNNERS = {
    "1": query_experiment_1,
    "2": query_experiment_2,
    "3": query_experiment_3,
}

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


def run(exp, ground_truth, model, vector_db):
    rows = []
    for item in ground_truth:
        q = item["spørgsmål"]
        relevant_titles = item["relevant_titles"]

        start = time.time()
        result = RUNNERS[exp](q, model, vector_db, relevant_titles=relevant_titles)
        elapsed = time.time() - start

        metrics = result.get("metrics") or {}
        p = metrics.get("precision", "")
        r = metrics.get("recall", "")
        f1 = metrics.get("f1", "")

        print(f"[{item['id']}] {q[:60]!r} ({elapsed:.1f} sek) "
              f"P={p} R={r} F1={f1}"
              + ("  [NEGATIV TEST - ingen facit]" if not relevant_titles else ""))

        rows.append([
            item["id"], q, result["antal_fundet"], round(elapsed, 1),
            p, r, f1,
            result.get("ny_søgestreng", ""),
            result.get("svar", ""),
            item["note"],
        ])
    return rows


def write_results_csv(exp, rows):
    out_path = f"resultater_eksperiment_{exp}.csv"
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_HEADER)
        writer.writerows(rows)
    print(f"\nResultater gemt i {out_path}")


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "alle"
    experiments_to_run = list(RUNNERS.keys()) if arg == "alle" else [arg]

    for exp in experiments_to_run:
        if exp not in RUNNERS:
            print("Vælg 1, 2 eller 3 (eller intet argument for alle tre), fx: python run_from_txt.py 1")
            sys.exit(1)

    ground_truth = load_ground_truth()
    print(f"Indlæste {len(ground_truth)} spørgsmål med facit fra '{GROUND_TRUTH_PATH}'")

    negative_tests = [r for r in ground_truth if not r["relevant_titles"]]
    if negative_tests:
        print(f"({len(negative_tests)} af dem er negative tests uden facit-film - metrics springes over for dem)")

    if any(exp != "1" for exp in experiments_to_run):
        start_llm()

    model, vector_db = build_database()

    for exp in experiments_to_run:
        rows = run(exp, ground_truth, model, vector_db)
        write_results_csv(exp, rows)

    print(f"\nFærdig. Kørte eksperiment(er): {', '.join(experiments_to_run)}")