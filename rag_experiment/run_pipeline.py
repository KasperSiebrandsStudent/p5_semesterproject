import time
import ollama
import pandas as pd
import sqlite3

# other files
from dataset import download_dataset, merge_datasets
from models.generation import generate_llm_answer as ask_llm, start_llm
from build_rag import construct_rag, load_model
from rag_helper import search, search_with_ids
from rag_experiment_2 import build_prompt
from rag_experiment_3 import rewrite_search_prompt, build_context, movie_assistant_prompt
from rag_experiment_4 import run_agent
from rag_experiment_6 import (
    rewrite_search_prompt as rewrite_search_prompt_6,
    build_context as build_context_6,
    movie_assistant_prompt as movie_assistant_prompt_6,
)
from rag_experiment_5 import (
    rewrite_search_prompt as rewrite_search_prompt_5,
    build_recommendation_context,
    movie_assistant_prompt as movie_assistant_prompt_5,
)
from recommendation import load_profile, recommend_movies
from data_helpers import search_multi
from build_db import DB_PATH
from metrics import evaluate_query_result, evaluate_query_result_ids


def build_database(skip_rebuild=False):
    """
    Download/merge the dataset and build the vector database.
    Shared setup used by both the interactive pipeline and run_from_txt.py.

    skip_rebuild is a placeholder for now - it doesn't do anything yet.
    Wiring it up to actually skip re-embedding requires knowing how
    construct_rag/load_model talk to Chroma (persistent client + collection
    name), which lives in build_rag.py. Once that's shared this can check
    if the collection is already populated and skip straight past the
    embedding step.
    """
    t0 = time.time()
    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)
    print(df.head())
    print(f"[TIMING] dataset download/merge: {time.time() - t0:.2f}s")

    t1 = time.time()
    model = load_model()
    print(f"[TIMING] embedding model load: {time.time() - t1:.2f}s")

    t2 = time.time()
    vector_db = construct_rag(model, df)
    print(f"[TIMING] vector db construct (incl. embedding all rows): {time.time() - t2:.2f}s")

    return model, vector_db


def query_experiment_1(query, model, vector_db, relevant_id_sets=None):
    """Core logic for experiment 1 (retrieval only) for a single query."""
    results, movie_ids = search_with_ids(vector_db, model, query)
    result = {"resultater": results, "movie_ids": movie_ids, "antal_fundet": len(results)}
    if relevant_id_sets:
        result = evaluate_query_result_ids(result, relevant_id_sets)
    return result


def query_experiment_2(query, model, vector_db, relevant_id_sets=None):
    """Core logic for experiment 2 (retrieval + plain LLM prompt) for a single query."""
    results, movie_ids = search_with_ids(vector_db, model, query)
    prompt = build_prompt(query, results)
    llm_response = ask_llm(system_prompt=prompt, user_input=query)
    result = {
        "resultater": results,
        "movie_ids": movie_ids,
        "antal_fundet": len(results),
        "svar": llm_response,
        "prompt": prompt,
    }
    if relevant_id_sets:
        result = evaluate_query_result_ids(result, relevant_id_sets)
    return result


def query_experiment_3(query, model, vector_db, relevant_id_sets=None):
    """Core logic for experiment 3 (query rewrite + retrieval + movie assistant) for a single query."""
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


def query_experiment_4(query, model, vector_db, relevant_titles=None, con=None):
    """Core logic for experiment 4 (agent with search/person/filter/details tools) for a single query."""
    if not DB_PATH.exists():
        raise RuntimeError("movies.db findes ikke - kør 'python build_db.py' først")

    close_con = con is None
    if con is None:
        con = sqlite3.connect(DB_PATH)

    answer, state = run_agent(query, model, vector_db, con)

    if close_con:
        con.close()

    result = {
        "resultater": state["retrieved"],
        "antal_fundet": len(state["retrieved"]),
        "svar": answer,
        "trace": state["trace"],
    }
    if relevant_titles:
        result = evaluate_query_result(result, relevant_titles)
    return result


def query_experiment_5(query, model, vector_db, relevant_titles=None):
    """
    Core logic for experiment 5 (no-vector: LLM rewrite -> retrieval ->
    user preference profile -> recommendation scoring -> LLM answer).

    vector_db is accepted but unused, so the call signature matches the
    other experiments.
    """
    llm_rewrite = ask_llm(
        system_prompt=rewrite_search_prompt_5(),
        user_input=query,
        think_effort=False,
    ).strip()

    raw_results = search_multi(
        llm_rewrite,
        per_term_limit=50,
        max_results=50,
    )

    profile = load_profile()

    recommended = recommend_movies(
        raw_results,
        profile,
        limit=10,
    )

    recommendation_context = build_recommendation_context(
        recommended
    )

    llm_response = ask_llm(
        system_prompt=movie_assistant_prompt_5(),
        user_input=query,
        llm_rewrite=llm_rewrite,
        db_output=(
            "Recommended movies:\n"
            + recommendation_context
        ),
    )

    # search_multi returns dicts with a "document" key.
    documents = [r["document"] for r in raw_results]

    result = {
        "resultater": documents,
        "antal_fundet": len(documents),
        "svar": llm_response,
        "ny_søgestreng": llm_rewrite,
        "kontekst": recommendation_context,
        "anbefalinger": recommended,
    }

    if relevant_titles:
        result = evaluate_query_result(result, relevant_titles)

    return result


def query_experiment_6(query, model, vector_db, relevant_titles=None):
    """
    Core logic for experiment 6 (no-vector: llm rewrite -> structured/keyword
    search via data_helpers.search_multi -> llm answer) for a single query.
    vector_db is accepted but unused, so the call signature matches the other
    experiments and run_from_txt.py can call it the same way.
    """
    llm_rewrite = ask_llm(
        system_prompt=rewrite_search_prompt_6(),
        user_input=query,
        think_effort=False,
    ).strip()

    raw_results = search_multi(llm_rewrite, per_term_limit=50, max_results=20)
    movie_context = build_context_6(raw_results)

    llm_response = ask_llm(
        system_prompt=movie_assistant_prompt_6(),
        user_input=query,
        llm_rewrite=llm_rewrite,
        db_output=movie_context,
    )

    # search_multi returns dicts with a "document" key, not plain strings like
    # the vector search does - unpack to plain text so metrics.py can match
    # facit-titler mod dem på samme måde som for de andre eksperimenter
    documents = [r["document"] for r in raw_results]

    result = {
        "resultater": documents,
        "antal_fundet": len(documents),
        "svar": llm_response,
        "ny_søgestreng": llm_rewrite,
        "kontekst": movie_context,
    }
    if relevant_titles:
        result = evaluate_query_result(result, relevant_titles)
    return result


def experiment_1(model, vector_db):
    print("experiment 1 now running")
    query_time = None

    while True:
        query = input("\nsearch (empty to stop): ")
        if query == "":
            break

        start_query_time = time.time()
        result = query_experiment_1(query, model, vector_db)
        query_time = time.time() - start_query_time

        for text in result["resultater"]:
            print("-", text[:120])
        print(f"Query time: {query_time:.2f} seconds")

    return query_time


def experiment_2(model, vector_db):
    print("experiment 2 now running")
    query_time = None
    llm_response = None

    while True:
        query = input("\nsearch (empty to stop): ")
        if query == "":
            break

        start_query_time = time.time()
        result = query_experiment_2(query, model, vector_db)
        query_time = time.time() - start_query_time
        llm_response = result["svar"]

        print(f"Query time: {query_time:.2f} seconds")

    return query_time, llm_response


def experiment_3(model, vector_db):
    print("experiment 3 now running")
    query_time = None
    llm_response = None

    while True:
        user_query = input("\nsearch (empty to stop): ")
        if user_query == "":
            break

        start_query_time = time.time()

        print("rewriting")
        result = query_experiment_3(user_query, model, vector_db)
        print("[DEBUG] llm rewrite:", result["ny_søgestreng"])
        print("[DEBUG] search results:", result["resultater"])
        print("[DEBUG] context:", result["kontekst"])

        query_time = time.time() - start_query_time
        llm_response = result["svar"]
        print(f"Query time: {query_time:.2f} seconds")

    return query_time, llm_response


def experiment_4(model, vector_db):
    print("experiment 4 now running")
    query_time = None
    llm_response = None
    con = sqlite3.connect(DB_PATH)

    while True:
        user_query = input("\nsearch (empty to stop): ")
        if user_query == "":
            break

        start_query_time = time.time()
        result = query_experiment_4(user_query, model, vector_db, con=con)
        query_time = time.time() - start_query_time
        llm_response = result["svar"]

        print(f"\n[STEPS] {len(result['trace'])}")
        for line in result["trace"]:
            print(" -", line)

        print("\n[ANSWER]")
        print(llm_response)
        print(f"Query time: {query_time:.2f} seconds")

    con.close()
    return query_time, llm_response


def experiment_5(model, vector_db):
    print("experiment 5 now running")
    query_time = None
    llm_response = None

    profile = load_profile()

    while True:
        user_query = input("\nsearch (empty to stop): ")
        if user_query == "":
            break

        start_query_time = time.time()

        print("rewriting")

        result = query_experiment_5(
            user_query,
            model,
            vector_db,
        )

        print("[DEBUG] llm rewrite:", result["ny_søgestreng"])
        print("[DEBUG] search results:", result["resultater"])
        print("[DEBUG] recommendations:")

        for i, recommendation in enumerate(
            result["anbefalinger"],
            1,
        ):
            title = recommendation["document"].split(". ", 1)[0]
            print(
                f"  {i}. {title}"
                f" | score="
                f"{recommendation['recommendation_score']:.3f}"
            )

        print("[DEBUG] recommendation context:")
        print(result["kontekst"])

        query_time = time.time() - start_query_time
        llm_response = result["svar"]

        print("\n[ANSWER]")
        print(llm_response)
        print(f"Query time: {query_time:.2f} seconds")

    return query_time, llm_response


def experiment_6(model, vector_db):
    print("experiment 6 now running")
    query_time = None
    llm_response = None

    while True:
        user_query = input("\nsearch (empty to stop): ")
        if user_query == "":
            break

        start_query_time = time.time()

        print("rewriting")
        result = query_experiment_6(user_query, model, vector_db)
        print("[DEBUG] llm rewrite:", result["ny_søgestreng"])
        print("[DEBUG] search results:", result["resultater"])
        print("[DEBUG] context:", result["kontekst"])

        query_time = time.time() - start_query_time
        llm_response = result["svar"]
        print(f"Query time: {query_time:.2f} seconds")

    return query_time, llm_response


if __name__ == "__main__":

    print("starting to download dataset")

    experiment_choice = input("choose experiment to run")

    # experiment 1 is retrieval only and does not need the llm
    if experiment_choice != "ex0":
        print("starting llm")
        start_llm()
        print("llm has started")

    startup_time = time.time()

    print("loading embedding model / building vector database")
    model, vector_db = build_database()
    print("vector database holds", vector_db.count(), "chunks")

    startup_time_end = time.time() - startup_time
    print(f"Startup time: {startup_time_end:.2f} seconds")

    if experiment_choice == "ex1":
        print("running rag experiment ex1 ")
        experiment_1(model, vector_db)

    elif experiment_choice == "ex2":
        print("running rag experiment ex2 ")
        experiment_2(model, vector_db)

    elif experiment_choice == "ex3":
        print("running rag experiment ex3 ")
        experiment_3(model, vector_db)

    elif experiment_choice == "ex4":
        print("running rag experiment ex4 ")
        experiment_4(model, vector_db)

    elif experiment_choice == "ex5":
        print("running rag experiment ex5 ")
        experiment_5(model, vector_db)

    elif experiment_choice == "ex6":
        print("running rag experiment ex6 ")
        experiment_6(model, vector_db)