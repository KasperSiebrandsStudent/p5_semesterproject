# import libraries
import time
import ollama

#other files
from dataset import download_dataset
from llm import start_llm, ask_llm
from rag_experiment_1 import extract_text, clean, chunk, load_model, embed_chunks, open_vector_database, create_vector_database, search
from rag_experiment_2 import build_prompt

def experiment_1(df):
    print("experiment 1 now running")

    # the pipeline from rag.py, no llm in this experiment
    model = load_model()
    vector_db = open_vector_database()

    # the database is saved on disk, so we only build it the first time
    if vector_db.count() == 0:
        extracted_text = extract_text(df)
        cleaned_text = clean(extracted_text)
        chunks = chunk(cleaned_text)
        embeddings = embed_chunks(model, chunks)
        vector_db = create_vector_database(chunks, embeddings)

    print("vector database holds", vector_db.count(), "chunks")

    while True:
        query = input("\nsearch (empty to stop): ")
        if query == "":
            break

        for text in search(vector_db, model, query):
            print("-", text[:120])


def experiment_2(df):
    print("experiment 2 now running")

    # same pipeline as experiment 1, the llm answers on top of the results
    model = load_model()
    vector_db = open_vector_database()

    if vector_db.count() == 0:
        extracted_text = extract_text(df)
        cleaned_text = clean(extracted_text)
        chunks = chunk(cleaned_text)
        embeddings = embed_chunks(model, chunks)
        vector_db = create_vector_database(chunks, embeddings)

    print("vector database holds", vector_db.count(), "chunks")

    while True:
        query = input("\nsearch (empty to stop): ")
        if query == "":
            break

        results = search(vector_db, model, query)
        prompt = build_prompt(query, results)
        ask_llm(prompt)

def experiment_3(df):
    print("experiment 3 now running")


def experiment_4(df):
    print("experiment 4 now running")



if __name__ == "__main__":
    
    print("starting to download dataset")
    # init dataset
    df = download_dataset()
    print(df.head())

    experiment_choice = input("choose experiment to run")

    # experiment 1 is retrieval only and does not need the llm
    if experiment_choice != "ex0":
        print("starting llm")
        start_llm()
        print("llm has started")

    if experiment_choice == "ex1":
        print("running rag experiment ex1 ")
        experiment_1(df)

    elif experiment_choice == "ex2":
        print("running rag experiment ex2 ")
        experiment_2(df)

    elif experiment_choice == "ex3":
        print("running rag experiment ex3 ")
        experiment_3(df)

    elif experiment_choice == "ex4":
        print("running rag experiment ex4 ")
        experiment_4(df)
