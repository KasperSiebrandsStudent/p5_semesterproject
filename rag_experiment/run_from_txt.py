"""
Kør de 10 testspørgsmål fra 'questions.txt' automatisk igennem eksperimenterne,
og gem resultat + tid i én CSV-fil pr. eksperiment (almindelig tekst, ingen
zip-format, så ingen risiko for at filen bliver beskadiget af
iCloud-synkronisering eller lignende).

Genbruger byggestenene fra run_pipeline.py (build_database og
query_experiment_1/2/3) i stedet for at genopfinde dem her. Databasen og
LLM'en startes kun ÉN gang, så alle eksperimenter kører på nøjagtig samme
grundlag og er sammenlignelige.

Brug:
    python run_from_txt.py          # kører eksperiment 1, 2 og 3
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

QUESTIONS_PATH = "questions.txt"

RUNNERS = {
    "1": query_experiment_1,
    "2": query_experiment_2,
    "3": query_experiment_3,
}

CSV_HEADER = ["Spørgsmål", "Antal fundet i alt", "Tid (sekunder)", "Ny søgestreng", "Svar"]


def load_questions():
    with open(QUESTIONS_PATH, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def run(exp, questions, model, vector_db):
    rows = []
    for q in questions:
        start = time.time()
        result = RUNNERS[exp](q, model, vector_db)
        elapsed = time.time() - start

        print(f"\n=== [eksperiment {exp}] [{q}] ({elapsed:.1f} sek) ===")
        if "ny_søgestreng" in result:
            print("LLM's søgestreng:", result["ny_søgestreng"])
        print("Fundet:", result["antal_fundet"], "chunks")
        if "svar" in result:
            print("\nLLM's svar:\n", result["svar"])

        rows.append([
            q,
            result["antal_fundet"],
            round(elapsed, 1),
            result.get("ny_søgestreng", ""),
            result.get("svar", ""),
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
            print("Eksperiment 4 er endnu ikke understøttet - send indholdet af rag_experiment_4.py.")
            print("Vælg 1, 2 eller 3 (eller intet argument for alle tre), fx: python run_from_txt.py 1")
            sys.exit(1)

    questions = load_questions()
    print(f"Indlæste {len(questions)} spørgsmål fra '{QUESTIONS_PATH}'")

    # eksperiment 1 er retrieval-only og kræver ikke llm'en - start den kun
    # hvis mindst ét af de valgte eksperimenter faktisk bruger den
    if any(exp != "1" for exp in experiments_to_run):
        start_llm()

    model, vector_db = build_database()

    for exp in experiments_to_run:
        rows = run(exp, questions, model, vector_db)
        write_results_csv(exp, rows)

    print(f"\nFærdig. Kørte eksperiment(er): {', '.join(experiments_to_run)}")