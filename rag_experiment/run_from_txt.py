"""
Kør alle spørgsmål fra 'ground_truth.csv' automatisk igennem et eller flere
eksperimenter, og gem resultat + precision/recall/F1 i én CSV-fil pr.
eksperiment.

ground_truth.csv indeholder BÅDE spørgsmål og facit (film_1..film_5), så
denne fil erstatter questions.txt som kilde til testspørgsmål.

Genbruger byggestenene fra run_pipeline.py (build_database og
query_experiment_1/2/3/4/6) - databasen og LLM'en startes kun ÉN gang, så
alle eksperimenter kører på nøjagtig samme grundlag og er sammenlignelige.

Brug:
    python run_from_txt.py          # kører eksperiment 1, 2, 3, 4 og 6 på alle spørgsmål
    python run_from_txt.py 1        # kører kun eksperiment 1
    python run_from_txt.py 2        # kører kun eksperiment 2
    python run_from_txt.py 3        # kører kun eksperiment 3
    python run_from_txt.py 4        # kører kun eksperiment 4
    python run_from_txt.py 6        # kører kun eksperiment 6
    python run_from_txt.py 4 10     # kører kun eksperiment 4, på de første 10 spørgsmål
"""

import csv
import sqlite3
import sys
import time

from models.generation import generate_llm_answer as ask_llm, start_llm
from build_db import DB_PATH
from ground_truth_ids import build_title_id_map, resolve_titles
from run_pipeline import (
    build_database,
    query_experiment_1,
    query_experiment_2,
    query_experiment_3,
    query_experiment_4,
    query_experiment_6,
)

GROUND_TRUTH_PATH = "ground_truth.csv"

RUNNERS = {
    "1": query_experiment_1,
    "2": query_experiment_2,
    "3": query_experiment_3,
    "4": query_experiment_4,
    "6": query_experiment_6,
}

CSV_HEADER = [
    "id", "spørgsmål", "antal_fundet", "tid_sekunder",
    "precision", "recall", "f1", "ny_søgestreng", "svar", "trace", "note",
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

    # eksperiment 4 bruger en sqlite-forbindelse (movies.db) - åbn den én
    # gang for hele kørslen i stedet for at åbne/lukke den for hvert spørgsmål
    con = sqlite3.connect(DB_PATH) if exp == "4" else None

    # eksperiment 1, 2 og 3 matcher facit på movie_id. 4 og 6 kører stadig på
    # titel-tekst, fordi deres søgeresultater ikke bærer et movie_id endnu
    title_map = build_title_id_map(vector_db) if exp in ("1", "2", "3") else None

    for item in ground_truth:
        q = item["spørgsmål"]
        relevant_titles = item["relevant_titles"]

        start = time.time()
        if exp == "4":
            result = RUNNERS[exp](q, model, vector_db, relevant_titles=relevant_titles, con=con)
        elif exp == "6":
            result = RUNNERS[exp](q, model, vector_db, relevant_titles=relevant_titles)
        else:
            relevant_id_sets = resolve_titles(title_map, relevant_titles)
            result = RUNNERS[exp](q, model, vector_db, relevant_id_sets=relevant_id_sets)
        elapsed = time.time() - start

        metrics = result.get("metrics") or {}
        p = metrics.get("precision", "")
        r = metrics.get("recall", "")
        f1 = metrics.get("f1", "")
        trace = " | ".join(result.get("trace", []))

        print(f"[{item['id']}] {q[:60]!r} ({elapsed:.1f} sek) "
              f"P={p} R={r} F1={f1}"
              + ("  [NEGATIV TEST - ingen facit]" if not relevant_titles else ""))

        rows.append([
            item["id"], q, result["antal_fundet"], round(elapsed, 1),
            p, r, f1,
            result.get("ny_søgestreng", ""),
            result.get("svar", ""),
            trace,
            item["note"],
        ])

    if con is not None:
        con.close()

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
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else None
    experiments_to_run = list(RUNNERS.keys()) if arg == "alle" else [arg]

    for exp in experiments_to_run:
        if exp not in RUNNERS:
            print("Vælg 1, 2, 3, 4 eller 6 (eller intet argument for alle), fx: python run_from_txt.py 1")
            sys.exit(1)

    ground_truth = load_ground_truth()
    if limit:
        ground_truth = ground_truth[:limit]
    print(f"Indlæste {len(ground_truth)} spørgsmål med facit fra '{GROUND_TRUTH_PATH}'")

    negative_tests = [r for r in ground_truth if not r["relevant_titles"]]
    if negative_tests:
        print(f"({len(negative_tests)} af dem er negative tests uden facit-film - metrics springes over for dem)")

    if any(exp != "1" for exp in experiments_to_run):
        start_llm()

    if "4" in experiments_to_run and not DB_PATH.exists():
        print("movies.db findes ikke - kør 'python build_db.py' først, før eksperiment 4 kan køre.")
        sys.exit(1)

    model, vector_db = build_database()

    for exp in experiments_to_run:
        rows = run(exp, ground_truth, model, vector_db)
        write_results_csv(exp, rows)

    print(f"\nFærdig. Kørte eksperiment(er): {', '.join(experiments_to_run)}")