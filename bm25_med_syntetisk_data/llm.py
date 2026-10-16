import os
import subprocess
import time
import requests

from ollama import chat, pull, list

MODEL = os.environ.get("OLLAMA_MODEL", "ministral-3:3b")
# kasper has installed 0.8 and the 2b versions
# pkill -f ollama TO stop ollama


def ensure_ollama_running():
    try:
        # Check if Ollama is already running
        requests.get("http://localhost:11434", timeout=1)
        print("Ollama is already running.")
        return

    except requests.exceptions.RequestException:
        print("Ollama is not running. Starting it...")

    # Start Ollama in the background
    subprocess.Popen(
        ["ollama", "serve"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Wait for Ollama to start
    for _ in range(20):
        try:
            requests.get("http://localhost:11434", timeout=1)
            print("Ollama started.")
            return
        except requests.exceptions.RequestException:
            time.sleep(0.5)

    raise RuntimeError("Could not start Ollama.")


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
        options={"num_predict": int(os.environ.get("OLLAMA_NUM_PREDICT", "30000")), "temperature": 0.3},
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

def start_llm():
    ensure_ollama_running()
    ensure_model()

if __name__ == "__main__":

    start_llm()

    while True:
        user_input = input("\nYou: ")


        if user_input.lower() in ["exit", "quit"]:
            break

        print("Mistral: ", end="", flush=True)
        ask_llm(system_prompt="You are a helpful assistant.", user_input=user_input)
