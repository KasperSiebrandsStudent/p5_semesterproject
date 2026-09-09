#libaires

# other files
from dataset import download_dataset, merge_datasets
from build_rag import construct_rag, load_model
from rag_helper import search
from llm import ensure_ollama_running

from ollama import chat, pull, list

MODEL = "qwen3.5:4b"


def ensure_model():
    models = list()

    installed_models = [
        model["model"]
        for model in models["models"]
    ]

    if MODEL not in installed_models:
        print(f"Model '{MODEL}' not found. Downloading...")
        pull(MODEL)
        print("Model downloaded.")


def start_llm():
    ensure_ollama_running()
    ensure_model()


def ask_llm(system_prompt, user_input, llm_rewrite=None, db_output=None, think_effort=False):

    prompt_parts = [f"User input:\n{user_input}"]

    if llm_rewrite:
        prompt_parts.append(f"Rewritten query:\n{llm_rewrite}")

    if db_output:
        prompt_parts.append(f"Database results:\n{db_output}")

    prompt = "\n\n".join(prompt_parts)

    stream = chat(
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": system_prompt,
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
        think=think_effort,
        stream=True,
    )

    thinking_started = False
    answer_started = False

    llm_response = ""

    for chunk in stream:
        thinking = chunk["message"].get("thinking", "")
        content = chunk["message"].get("content", "")

        if thinking:
            if not thinking_started:
                print("\n[THINKING]")
                thinking_started = True
            print(thinking, end="", flush=True)

        if content:
            if not answer_started:
                print("\n\n[ANSWER]")
                answer_started = True
            print(content, end="", flush=True)
            llm_response += content

    print()

    return llm_response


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
        "If none of them fit, say so clearly. Do not invent movies that are not listed."
    )

def build_context(results):
    # just formats retrieved movies as context, no instructions here
    context = ""
    for text in results:
        context = context + "- " + text + "\n"
    return context

if __name__ == "__main__":

    print("experiment qwen3.5:4b now running")

    metadata_df, credits_df, keywords_df, links_df, ratings_df = download_dataset()
    df = merge_datasets(metadata_df, credits_df, keywords_df, links_df, ratings_df)

    # same pipeline as experiment 3, but talking to qwen3.5:4b instead of the shared model in llm.py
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
