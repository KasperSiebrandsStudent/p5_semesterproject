import json
import os
import sys

import requests

URL = os.environ.get("OLLAMA_URL", "http://172.24.198.45:11434")
MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:4b")
SHOW_THINKING = os.environ.get("SHOW_THINKING") == "1"


def ask(messages):
    r = requests.post(
        f"{URL}/api/chat",
        stream=True,
        timeout=300,
        json={"model": MODEL, "messages": messages},
    )
    r.raise_for_status()
    answer = ""
    announced = False
    for line in r.iter_lines():
        if not line:
            continue
        msg = json.loads(line)["message"]
        if msg.get("thinking"):
            if SHOW_THINKING:
                print(msg["thinking"], end="", flush=True, file=sys.stderr)
            elif not announced:
                print("(thinking...)", file=sys.stderr)
                announced = True
        if msg.get("content"):
            answer += msg["content"]
            print(msg["content"], end="", flush=True)
    print()
    return answer


def main():
    print(f"Chatting with {MODEL} at {URL}. Type 'exit' or press Ctrl-C to quit.\n")
    messages = []
    while True:
        try:
            user = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if user.lower() in ("exit", "quit", ""):
            break
        messages.append({"role": "user", "content": user})
        print("AI:  ", end="", flush=True)
        answer = ask(messages)
        messages.append({"role": "assistant", "content": answer})
        print()


if __name__ == "__main__":
    main()