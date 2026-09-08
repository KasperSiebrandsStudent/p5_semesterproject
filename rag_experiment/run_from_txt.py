"""
Kør de 10 testspørgsmål fra 'questions.txt' automatisk igennem et af
eksperimenterne, og gem resultat + tid i en CSV-fil (almindelig tekst,
ingen zip-format, så ingen risiko for at filen bliver beskadiget af
iCloud-synkronisering eller lignende).

Genbruger byggestenene fra run_pipeline.py (build_database og
query_experiment_1/2/3) i stedet for at genopfinde dem her.

Brug:
    python run_from_txt.py 1
    python run_from_txt.py 2
    python run_from_txt.py 3

Eksperiment 4 er endnu ikke tilføjet - send indholdet af rag_experiment_4.py.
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


def load_questions():
    with open(QUESTIONS_PATH, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def run(exp, questions, model, vector_db):
    rows = []
    for q in questions:
        start = time.time()
        result = RUNNERS[exp](q, model, vector_db)
        elapsed = time.time() - start

        print(f"\n=== [{q}] ({elapsed:.1f} sek) ===")
        if "ny_søgestreng" in result:
            print("LLM's søgestreng:", result["ny_søgestreng"])
        print("Fundet:", result["antal_fundet"], "chunks")
        if "svar" in result:
            print("\nLLM's svar:\n", result["svar"])

        rows.append([q, result["antal_fundet"], round(elapsed, 1)])
    return rows


def write_results_csv(exp, rows):
    out_path = f"resultater_eksperiment_{exp}.csv"
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Spørgsmål", "Antal fundet i alt", "Tid (sekunder)"])
        writer.writerows(rows)
    print(f"\nResultater gemt i {out_path}")


if __name__ == "__main__":
    exp = sys.argv[1] if len(sys.argv) > 1 else "1"
    if exp not in RUNNERS:
        print("Eksperiment 4 er endnu ikke understøttet - send indholdet af rag_experiment_4.py.")
        print("Vælg 1, 2 eller 3 indtil da, fx: python run_from_txt.py 1")
        sys.exit(1)

    questions = load_questions()
    print(f"Indlæste {len(questions)} spørgsmål fra '{QUESTIONS_PATH}'")

    if exp != "1":
        start_llm()

    model, vector_db = build_database()

    rows = run(exp, questions, model, vector_db)
    write_results_csv(exp, rows)