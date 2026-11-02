#libaires 

# other files
from dataset import download_dataset, merge_datasets
from build_rag import construct_rag, load_model
from rag_helper import search
from models.generation import generate_llm_answer as ask_llm, start_llm



def build_prompt(query, results):
    # the movies found by the search become the context for the llm
    context = ""
    for text in results:
        context = context + "- " + text + "\n"

    prompt = (
        "You are a movie assistant. Use only the movies listed below.\n"
        "Describe the ones that fit the question and say why they fit.\n"
        "Be short and precise, one sentence per movie, at most four movies.\n"
        "If none of them fit, say so.\n\n"
        "Movies:\n" + context + "\n"
        "Question: " + query
    )

    return prompt


if __name__ == "__main__":
    
    print("experiment 2 now running")

    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)

    # same pipeline as experiment 1, the llm answers on top of the results
    start_llm()
    
    model = load_model()
    vector_db = construct_rag(model, df)
    print("vector database holds", vector_db.count(), "chunks")

    while True:
        query = input("\nsearch (empty to stop): ")
        if query == "":
            break

        results = search(vector_db, model, query)
        prompt = build_prompt(query, results)
        
        llm_response = ask_llm(
            system_prompt=prompt,
            user_input=query,
        )

