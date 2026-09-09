"""
Kør de samme testspørgsmål fra 'questions.txt' automatisk igennem qwen3.5:4b-eksperimentet
(rag_exp_qwen4b.py), og gem resultat + tid i en CSV-fil (samme format som run_from_txt.py,
bare for qwen3.5:4b i stedet for den delte model i llm.py).

Genbruger build_database fra run_pipeline.py, så databasen bygges på nøjagtig samme
grundlag som de andre eksperimenter og resultaterne er sammenlignelige.

Brug:
    python run_from_txt_qwen4b.py
"""

import csv
import time

from run_pipeline import build_database
from rag_helper import search
from llm_4b import start_llm, ask_llm
from rag_exp_qwen4b import (
    rewrite_search_prompt,
    movie_assistant_prompt,
    build_context,
)

QUESTIONS_PATH = "questions.txt"
CSV_HEADER = ["Spørgsmål", "Antal fundet i alt", "Tid (sekunder)", "Ny søgestreng", "Svar"]


def load_questions():
    with open(QUESTIONS_PATH, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def query_experiment_qwen4b(query, model, vector_db):
    """Core logic for the qwen3.5:4b experiment (query rewrite + retrieval + movie assistant) for a single query."""
    llm_rewrite = ask_llm(
        system_prompt=rewrite_search_prompt(),
        user_input=query,
        think_effort=False,
    )
    results = search(vector_db, model, llm_rewrite)
    movie_context = build_context(results)
    llm_response = ask_llm(
        system_prompt=movie_assistant_prompt(),
        user_input=query,
        llm_rewrite=llm_rewrite,
        db_output=movie_context,
    )
    return {
        "resultater": results,
        "antal_fundet": len(results),
        "svar": llm_response,
        "ny_søgestreng": llm_rewrite,
        "kontekst": movie_context,
    }


def run(questions, model, vector_db):
    rows = []
    for q in questions:
        start = time.time()
        result = query_experiment_qwen4b(q, model, vector_db)
        elapsed = time.time() - start

        print(f"\n=== [qwen3.5:4b] [{q}] ({elapsed:.1f} sek) ===")
        print("LLM's søgestreng:", result["ny_søgestreng"])
        print("Fundet:", result["antal_fundet"], "chunks")
        print("\nLLM's svar:\n", result["svar"])

        rows.append([
            q,
            result["antal_fundet"],
            round(elapsed, 1),
            result["ny_søgestreng"],
            result["svar"],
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
    questions = load_questions()
    print(f"Indlæste {len(questions)} spørgsmål fra '{QUESTIONS_PATH}'")

    start_llm()

    model, vector_db = build_database()

    rows = run(questions, model, vector_db)
    write_results_csv(rows)

    print("\nFærdig.")
