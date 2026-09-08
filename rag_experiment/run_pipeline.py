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


def experiment_1(model, vector_db):
    print("experiment 1 now running")

    while True:

        query = input("\nsearch (empty to stop): ")
        if query == "":
            break

        start_query_time = time.time()

        for text in search(vector_db, model, query):
            print("-", text[:120])

        query_time = time.time() - start_query_time
        print(f"Query time: {query_time:.2f} seconds")

    return query_time  # Return the query time for performance analysis


def experiment_2(model, vector_db):
    print("experiment 2 now running")

    while True:

        query = input("\nsearch (empty to stop): ")
        if query == "":
            break

        start_query_time = time.time()

        results = search(vector_db, model, query)
        prompt = build_prompt(query, results)
        llm_response = ask_llm(
            system_prompt=prompt,
            user_input=query,
        )

        query_time = time.time() - start_query_time
        print(f"Query time: {query_time:.2f} seconds")

    return query_time, llm_response  # Return the query time for performance analysis


def experiment_3(model, vector_db):
    print("experiment 3 now running")

    while True:
        user_query = input("\nsearch (empty to stop): ")
        if user_query == "":
            break

        start_query_time = time.time()

        print("rewriting")
        llm_rewrite = ask_llm(
            system_prompt=rewrite_search_prompt(),
            user_input=user_query,
            think_effort=False
        )
        print("[DEBUG]llm rewrite:", llm_rewrite)

        results = search(vector_db, model, llm_rewrite)
        print("[DEBUG]search results:", results)

        movie_context = build_context(results)
        print("[DEBUG]context:", movie_context)

        llm_response = ask_llm(
            system_prompt=movie_assistant_prompt(),
            user_input=user_query,
            llm_rewrite=llm_rewrite,
            db_output=movie_context
        )

        query_time = time.time() - start_query_time
        print(f"Query time: {query_time:.2f} seconds")

    return query_time, llm_response  # Return the query time for performance analysis


def experiment_4(model, vector_db):
    print("experiment 4 now running")


if __name__ == "__main__":

    print("starting to download dataset")

    # init dataset
    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)

    print(df.head())

    experiment_choice = input("choose experiment to run")

    # experiment 1 is retrieval only and does not need the llm
    if experiment_choice != "ex0":
        print("starting llm")
        start_llm()
        print("llm has started")

    startup_time = time.time()

    print("loading embedding model")
    model = load_model()

    print("building / loading vector database")
    vector_db = construct_rag(model, df)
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