"""
Kør de 10 testspørgsmål fra 'Testdokument_eksperiment_1-4.xlsx' automatisk
igennem et af eksperimenterne, i stedet for at skrive dem i hånden i terminalen.

Brug:
    python run_from_document.py 1
    python run_from_document.py 2
    python run_from_document.py 3

Eksperiment 4 er endnu ikke tilføjet her - send indholdet af rag_experiment_4.py,
så bliver den lagt ind på samme måde som de tre andre.

Scriptet henter spørgsmålene fra fanen "Testspørgsmål" og skriver automatisk
"Antal fundet i alt" og "Tid (sekunder)" (og for eksp. 3: LLM's omskrevne
søgestreng) tilbage i den rigtige eksperiment-fane. "Antal fundet relevante"
og Ja/Nej-vurderingerne skal I stadig selv udfylde ved at læse resultaterne
igennem - det kræver et menneskeligt skøn og kan ikke automatiseres.
"""

import sys
import time
from openpyxl import load_workbook

from dataset import download_dataset, merge_datasets
from build_rag import construct_rag, load_model
from rag_helper import search
from llm import start_llm, ask_llm

from rag_experiment_2 import build_prompt
from rag_experiment_3 import rewrite_search_prompt, movie_assistant_prompt, build_context

XLSX_PATH = "Testdokument_eksperiment_1-4.xlsx"
SHEET_NAMES = {"1": "Eksperiment 1", "2": "Eksperiment 2", "3": "Eksperiment 3", "4": "Eksperiment 4"}


def header_map(ws):
    # slår kolonnenavne op dynamisk, så scriptet ikke er afhængigt af kolonnernes rækkefølge
    return {ws.cell(row=1, column=c).value: c for c in range(1, ws.max_column + 1)}


def load_questions():
    wb = load_workbook(XLSX_PATH)
    ws = wb["Testspørgsmål"]
    questions = [ws.cell(row=r, column=2).value for r in range(2, 12)]
    wb.close()
    return questions


def build_database():
    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)
    model = load_model()
    vector_db = construct_rag(model, df)
    return model, vector_db


def run_experiment_1(q, model, vector_db):
    results = search(vector_db, model, q)
    return {"antal_fundet": len(results)}


def run_experiment_2(q, model, vector_db):
    results = search(vector_db, model, q)
    prompt = build_prompt(q, results)
    answer = ask_llm(system_prompt=prompt, user_input=q)
    return {"antal_fundet": len(results), "svar": answer}


def run_experiment_3(q, model, vector_db):
    llm_rewrite = ask_llm(system_prompt=rewrite_search_prompt(), user_input=q, think_effort=False)
    results = search(vector_db, model, llm_rewrite)
    movie_context = build_context(results)
    answer = ask_llm(
        system_prompt=movie_assistant_prompt(),
        user_input=q,
        llm_rewrite=llm_rewrite,
        db_output=movie_context,
    )
    return {"antal_fundet": len(results), "svar": answer, "ny_søgestreng": llm_rewrite}


RUNNERS = {"1": run_experiment_1, "2": run_experiment_2, "3": run_experiment_3}


def run(exp, questions, model, vector_db):
    rows = []
    for q in questions:
        row = {}
        if not q:
            rows.append(row)
            continue

        start = time.time()
        row.update(RUNNERS[exp](q, model, vector_db))
        row["tid"] = time.time() - start

        print(f"\n=== [{q}] ({row['tid']:.1f} sek) ===")
        if "ny_søgestreng" in row:
            print("LLM's søgestreng:", row["ny_søgestreng"])
        print("Fundet:", row["antal_fundet"], "chunks")
        if "svar" in row:
            print("\nLLM's svar:\n", row["svar"])

        rows.append(row)
    return rows


def write_back(sheet_name, rows):
    wb = load_workbook(XLSX_PATH)
    ws = wb[sheet_name]
    cols = header_map(ws)
    for i, row in enumerate(rows):
        r = i + 2  # række 2 = spørgsmål 1, osv.
        if "antal_fundet" not in row:
            continue
        ws.cell(row=r, column=cols["Antal fundet i alt"], value=row["antal_fundet"])
        ws.cell(row=r, column=cols["Tid (sekunder)"], value=round(row["tid"], 1))
        if "ny_søgestreng" in row and "LLM's omskrevne søgestreng" in cols:
            ws.cell(row=r, column=cols["LLM's omskrevne søgestreng"], value=row["ny_søgestreng"])
    wb.save(XLSX_PATH)
    wb.close()


if __name__ == "__main__":
    exp = sys.argv[1] if len(sys.argv) > 1 else "1"
    if exp not in RUNNERS:
        print("Eksperiment 4 er endnu ikke understøttet af dette script - send indholdet af rag_experiment_4.py.")
        print("Vælg 1, 2 eller 3 indtil da, fx: python run_from_document.py 1")
        sys.exit(1)

    questions = load_questions()
    print(f"Indlæste {len([q for q in questions if q])} spørgsmål fra '{XLSX_PATH}'")

    if exp != "1":
        start_llm()
    model, vector_db = build_database()

    rows = run(exp, questions, model, vector_db)
    write_back(SHEET_NAMES[exp], rows)

    print(f"\nFærdig! 'Antal fundet i alt' og 'Tid' er skrevet ind i fanen '{SHEET_NAMES[exp]}' automatisk.")