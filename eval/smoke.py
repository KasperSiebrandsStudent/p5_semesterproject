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
        events = {event["id"]: event["data"] for event in state["request_trace"]["events"]}
        print(f"{question!r}: {state['status']} in {state['elapsed']} s, route {result.get('route')}")
        print("   ", (result.get("answer") or "").replace("\n", " ")[:200])

        if state["status"] != "complete" or not result.get("answer"):
            raise SystemExit(f"No answer to {question!r}: {state.get('error')}")
        if result["route"]["tool"] != tool:
            raise SystemExit(f"{question!r} was routed to {result['route']['tool']}, not {tool}")
        if tool == "search_db":
            if not any(events.get("search-execution", {}).get("results_per_source", {}).values()):
                raise SystemExit(f"The search for {question!r} found nothing")
            if events["citations"]["invalid"]:
                raise SystemExit(f"The answer cites programmes that were not found: {events['citations']['invalid']}")
    print("Both questions were answered.")


if __name__ == "__main__":
    main()
