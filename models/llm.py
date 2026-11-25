import requests
import os

from ollama import Client
from config import load_yaml
from eval.tracing import operation, record_usage
from models.response_language import response_instruction
from models.output_errors import ModelOutputError

LLM_CONFIG = load_yaml("llm.yaml")

HOST = os.getenv("OLLAMA_HOST", LLM_CONFIG["host"])
client = Client(host=HOST)

MODEL = LLM_CONFIG["model"]

# Ollama unloads a model after 5 minutes without calls, and the next question
# then waits for it to load again. Keep both models in memory for an hour.
KEEP_ALIVE = LLM_CONFIG["keep_alive"]
# kasper has installed 0.8 and the 2b versions


def ensure_ollama_running():
    try:
        requests.get(HOST, timeout=LLM_CONFIG["health_check_timeout"])
        print("Ollama is running.")
    except requests.exceptions.RequestException:
        raise RuntimeError(f"Cannot reach Ollama at {HOST}. Start it with the Jenkins job (ACTION=START).")


def ensure_model():
    print(f"Checking LLM model '{MODEL}'...")
    models = client.list()

    installed_models = [
        model["model"]
        for model in models["models"]
    ]

    if MODEL not in installed_models:
        print(f"Model '{MODEL}' not found. Downloading...")
        client.pull(MODEL)
        print("Model downloaded.")
    else:
        print(f"LLM model '{MODEL}' is available.")


def ask_llm(system_prompt, user_input, llm_rewrite=None, db_output=None, think_effort=False,
            quiet=False, show_thinking=False, trace=None, history=(), history_summary="", response_language=None):
    # quiet=True: do not print, only return the text (used for internal steps)
    # show_thinking=True: also print the model's reasoning

    prompt_parts = [f"User input:\n{user_input}"]

    if llm_rewrite:
        prompt_parts.append(f"Rewritten query:\n{llm_rewrite}")

    if db_output:
        prompt_parts.append(f"Database results:\n{db_output}")

    if history_summary:
        prompt_parts.append(f"Summary of earlier chat turns (for context):\n{history_summary}")

    # Put the selected presentation language after source text and history too.
    # Otherwise the answer model may imitate the language of the last metadata.
    if response_language:
        prompt_parts.append(response_instruction(response_language))

    prompt = "\n\n".join(prompt_parts)

    if trace is not None:
        trace.mark("llm_called")
    with operation("call", "Ollama chat", model=MODEL,
                   **({"response_language": response_language} if response_language else {})) as event:
        stream = client.chat(
            model=MODEL,
            messages=[
                {
                    "role": "system",
                    "content": system_prompt,
                },
                *[
                    message
                    for question, answer in history
                    for message in (
                        {"role": "user", "content": question},
                        {"role": "assistant", "content": answer},
                    )
                ],
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
            think=think_effort,
            stream=True,
            keep_alive=KEEP_ALIVE,
            options=LLM_CONFIG["request"],
        )

        thinking_started = False
        answer_started = False

        llm_response = ""
        completed = False
        done_reason = None
        thinking_chars = 0

        for chunk in stream:
            if chunk.get("done"):
                completed = True
                done_reason = chunk.get("done_reason")
                record_usage(event, chunk)
            thinking = chunk["message"].get("thinking", "") or ""
            content = chunk["message"].get("content", "") or ""
            thinking_chars += len(thinking)

            if thinking and show_thinking and not quiet:
                if not thinking_started:
                    print("\n[THINKING]")
                    thinking_started = True
                print(thinking, end="", flush=True)

            if content:
                if not answer_started:
                    if trace is not None:
                        trace.mark("llm_start_writing")
                    if not quiet:
                        print()
                    answer_started = True
                if not quiet:
                    print(content, end="", flush=True)
                llm_response += content
                if trace is not None:
                    trace.record["streamed_answer"] = llm_response

        event.update(done_reason=done_reason, stream_completed=completed,
                     content_chars=len(llm_response), thinking_chars=thinking_chars)
        if trace is not None:
            trace.mark("llm_done_writing")
        if not completed:
            raise ModelOutputError("incomplete_model_stream", MODEL,
                                   "The stream ended without a completion event.",
                                   content_chars=len(llm_response), thinking_chars=thinking_chars)
        if not llm_response.strip():
            raise ModelOutputError("empty_model_response", MODEL,
                                   "The model completed without visible answer text.",
                                   done_reason=done_reason, content_chars=len(llm_response),
                                   thinking_chars=thinking_chars)

    if not quiet:
        print()
    return llm_response


def start_llm():
    print(f"Starting LLM runtime at {HOST}...")
    ensure_ollama_running()
    ensure_model()
    print("LLM runtime ready.")


if __name__ == "__main__":

    start_llm()

    while True:
        user_input = input("\nYou: ")

        if user_input.lower() in ["exit", "quit"]:
            break

        print("Mistral: ", end="", flush=True)
        ask_llm(system_prompt="You are a helpful assistant.", user_input=user_input)
