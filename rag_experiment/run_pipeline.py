# import libraries
import time
import ollama
import pandas as pd

# other files
from dataset import download_dataset, merge_datasets
from llm import start_llm, ask_llm
from build_rag import construct_rag, load_model
from rag_helper import search
from rag_experiment_2 import build_prompt
from rag_experiment_3 import rewrite_search_prompt, build_context, movie_assistant_prompt
from metrics import evaluate_query_result


def build_database():
    """
    Download/merge the dataset and build the vector database.
    Shared setup used by both the interactive pipeline and run_from_txt.py.
    """
    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)
    print(df.head())

    model = load_model()
    vector_db = construct_rag(model, df)
    return model, vector_db


def query_experiment_1(query, model, vector_db, relevant_titles=None):
    """Core logic for experiment 1 (retrieval only) for a single query."""
    results = search(vector_db, model, query)
    result = {"resultater": results, "antal_fundet": len(results)}
    if relevant_titles:
        result = evaluate_query_result(result, relevant_titles)
    return result


def query_experiment_2(query, model, vector_db, relevant_titles=None):
    """Core logic for experiment 2 (retrieval + plain LLM prompt) for a single query."""
    results = search(vector_db, model, query)
    prompt = build_prompt(query, results)
    llm_response = ask_llm(system_prompt=prompt, user_input=query)
    result = {
        "resultater": results,
        "antal_fundet": len(results),
        "svar": llm_response,
        "prompt": prompt,
    }
    if relevant_titles:
        result = evaluate_query_result(result, relevant_titles)
    return result


def query_experiment_3(query, model, vector_db, relevant_titles=None):
    """Core logic for experiment 3 (query rewrite + retrieval + movie assistant) for a single query."""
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
    result = {
        "resultater": results,
        "antal_fundet": len(results),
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

    return query_time  # Return the query time for performance analysis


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

    return query_time, llm_response  # Return the query time for performance analysis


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

    return query_time, llm_response  # Return the query time for performance analysis


def experiment_4(model, vector_db):
    print("experiment 4 now running")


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