#libaires 

# other files
from dataset import download_dataset, merge_datasets
from build_rag import construct_rag, load_model
from rag_helper import search
from llm import start_llm, ask_llm

def rewrite_search_prompt():
    return (
        "You are a search query rewriter for a video metadata database of movie titles and overviews.\n"
        "Rewrite the user's request into a short search query (max 10 keywords) optimized for semantic search.\n"
        "If the request describes something with a well-known name (an animal breed, a specific object, a famous "
        "character), use that specific name instead of the generic description.\n"
        "Example: 'movie with black and white spotted dogs' -> 'dalmatian dog movie'\n"
        "Output only the keywords, nothing else."
    )

def movie_assistant_prompt():
    # system prompt for the answering task
    return (
        "You are a movie assistant. Use only the movies listed under 'Database results'.\n"
        "Describe the ones that fit the user's question and say why they fit.\n"
        "If none of them fit, say so clearly. Do not invent movies that are not listed.\n\n"
        "You will also be given a 'Rewritten query'. This is NOT something the user said — "
        "it is a set of search keywords generated internally to query the database, and it may "
        "contain assumptions, genres, or details the user never mentioned. Never treat it as the "
        "user's request, never quote it back to them, and never attribute its contents to the "
        "user. Base your understanding of what the user wants strictly on 'User input'. You may "
        "only refer to the rewritten query if the user explicitly asks how the search was performed."
    )

def build_context(results):
    # just formats retrieved movies as context, no instructions here
    context = ""
    for text in results:
        context = context + "- " + text + "\n"
    return context

if __name__ == "__main__":
    
    print("experiment 3 now running")

    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)

    # same pipeline as experiment 1, the llm answers on top of the results
    start_llm() 
    
    model = load_model()
    vector_db = construct_rag(model, df)
    print("vector database holds", vector_db.count(), "chunks")

    while True:
        user_query = input("\nsearch (empty to stop): ")
        if user_query == "":
            break

        print("rewriting")
        llm_rewrite = ask_llm(
            system_prompt=rewrite_search_prompt(),
            user_input=user_query,
            think_effort=False
        )
        print("[DEBUG]llm rewrite:", llm_rewrite)

        results = search(vector_db, model, llm_rewrite)

        movie_context = build_context(results)
        print("[DEBUG]context:", movie_context)

        llm_response = ask_llm(
            system_prompt=movie_assistant_prompt(),
            user_input=user_query,
            llm_rewrite=llm_rewrite,
            db_output=movie_context
        )