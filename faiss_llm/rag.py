from models.generation import generate_llm_answer as ask_llm, start_llm

# Ensure the local LLM server is running before any calls
start_llm()


def generate_answer(query: str, docs: list, quiet: bool = True):
    """Generate a natural‑language answer using the local LLM.

    Parameters
    ----------
    query: str
        The original user query.
    docs: list[dict]
        List of candidate documents that contain a ``text`` field.

    Returns
    -------
    str
        The LLM’s answer.
    """
    # Build a short context from the document texts.
    context = "\n".join(f"{d['id']}: {d.get('text', '')}" for d in docs)
    # Construct the prompt that will be sent to the local LLM.
    prompt = f"Documents:\n{context}\nQuestion: {query}\nAnswer:"
    system_prompt = "You are a helpful assistant. Use only the provided documents to answer the question."
    # quiet=False streams the answer to the terminal while it is generated.
    answer = ask_llm(system_prompt=system_prompt, user_input=prompt, quiet=quiet)
    return answer.strip()