"""Ask the running chat two questions and check that both are answered.

    python -m eval.smoke --url http://127.0.0.1:8766

The last step of the Jenkinsfile. One question needs a search, the other one
not, so both branches of the graph are run. Stops with an error if an answer
is missing, if the search finds nothing, or if the answer cites a programme
that was not found.
"""
import argparse
import json
import time
from urllib.request import Request, urlopen

QUESTIONS = [
    ("Find a crime film", "search_db"),
    ("Hi, what can you help me with?", "llm_answer"),
]


def call(url, data=None):
    body = json.dumps(data).encode() if data else None
    request = Request(url, data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def wait_for_chat(url, minutes):
    """The chat answers when its indexes and the models are loaded."""
    for _ in range(minutes * 6):
        try:
            return call(url + "/api/status")
        except OSError:
            time.sleep(10)
    raise SystemExit(f"The chat on {url} did not start within {minutes} minutes")


def ask(url, question):
    job = call(url + "/api/questions", {"question": question})["id"]
    state = call(url + "/api/jobs/" + job)
    while state["status"] == "running":
        time.sleep(2)
        state = call(url + "/api/jobs/" + job)
    return state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8766")
    parser.add_argument("--minutes", type=int, default=30)
    args = parser.parse_args()

    wait_for_chat(args.url, args.minutes)
    for question, tool in QUESTIONS:
        state = ask(args.url, question)
        result = state.get("result") or {}
        steps_by_label = {step["label"]: step.get("data", {}) for step in state.get("steps", [])}
        route = steps_by_label.get("Route query", {}).get("route", {})
        tool_picked = route.get("tool") if isinstance(route, dict) else route
        print(f"{question!r}: {state.get('status')} in {state.get('elapsed')} s, route {route}")
        print("   ", (result.get("answer") or "").replace("\n", " ")[:200])

        if state.get("status") != "complete" or not result.get("answer"):
            raise SystemExit(f"No answer to {question!r}: {state.get('error')}")
        if tool_picked != tool:
            raise SystemExit(f"{question!r} was routed to {tool_picked}, not {tool}")
        if tool == "search_db":
            results_per_source = steps_by_label.get("BM25 database search", {}).get("results_per_source", {})
            if not any(results_per_source.values()):
                raise SystemExit(f"The search for {question!r} found nothing")
            invalid = steps_by_label.get("Check citations", {}).get("invalid", [])
            if invalid:
                raise SystemExit(f"The answer cites programmes that were not found: {invalid}")
    print("Both questions were answered.")


if __name__ == "__main__":
    main()
