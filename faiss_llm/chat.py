# faiss_llm/chat.py
# Interactive terminal pipeline for the FAISS experiment, same steps as the BM25 orchestrator:
#   1. Understand intent  (LLM: movie request -> filled XML query, anything else -> direct answer)
#   2. Search             (semantic FAISS search + the template's filters)
#   3. Write answer       (LLM, streamed, must cite ids)
#   4. Check citations    (all cited ids must be in the results, one retry if not)
#   5. Fact-check         (second LLM call compares the answer with the results)
#
# There is no "merge sources" step: both PSMs live in one index, so scores are already comparable.

import re

from bm25.llm import ask_llm, start_llm
from bm25.query_builder import build_system_prompt, load_template, parse_filled_query
from bm25.tracing import Trace

from .search import index, run_query

TOP_K = 5

ANSWER_PROMPT = (
    "You recommend movies using ONLY the database results provided. "
    "After every movie you mention, cite its id exactly as written in square brackets, "
    "for example [PSM1:123]. Never mention a movie that is not in the results. "
    "If no result fits the request, say so clearly."
)

CRITIC_PROMPT = (
    "You are a strict fact checker. Compare the ANSWER with the DATABASE RESULTS. "
    "Reply with exactly 'OK' if every claim in the answer is supported by the results. "
    "Otherwise list each unsupported claim on its own line."
)


def year_of(movie):
    return (movie.get("releaseDate") or "")[:4] or "?"


def understand(query, template, system_prompt, trace):
    """One LLM call decides: movie request -> filled query, anything else -> direct answer."""
    trace.step("Understand intent")
    raw = ask_llm(system_prompt=system_prompt, user_input=query, quiet=True)

    if "<movieQuery>" not in raw and raw.strip():
        trace.add(route="direct", llm_output=raw)
        return None, raw.strip()

    filled = parse_filled_query(raw, template)
    if not filled:
        filled = [(template["keywords"], query)]

    parsed = [
        {"field": spec.tag, "mode": spec.get("mode"), "value": value} for spec, value in filled
    ]
    print("Searching: " + ", ".join(f"{p['field']}={p['value']}" for p in parsed))
    trace.add(route="search", llm_output=raw, parsed=parsed)
    return filled, None


def hits_record(hits):
    return [
        {"uid": movie["uid"], "title": movie["title"], "score": round(score, 3)}
        for score, movie in hits
    ]


def search(filled, trace):
    trace.step("Search the index")
    hits = run_query(filled, TOP_K)

    if not hits:
        relaxed = [(spec, value) for spec, value in filled if spec.get("mode") == "search"]
        if relaxed and len(relaxed) < len(filled):
            print("No hits with the filters, searching again without them.")
            hits = run_query(relaxed, TOP_K)

    trace.add(hits=hits_record(hits))
    return hits


def format_for_llm(hits):
    lines = []
    for _, movie in hits:
        lines.append(
            f"- [{movie['uid']}] {movie['title']} ({year_of(movie)})\n"
            f"  Director: {movie['director'] or 'unknown'}; "
            f"Cast: {', '.join(movie['castList'][:8]) or 'unknown'}\n"
            f"  {movie['description'] or 'No description available.'}"
        )
    return "\n".join(lines)


def write_answer(query, context, trace, feedback=""):
    trace.step("Write answer")
    answer = ask_llm(
        system_prompt=ANSWER_PROMPT + feedback,
        user_input=query,
        db_output=context,
    )
    trace.add(answer=answer)
    return answer


def verify(answer, hits, trace):
    trace.step("Check citations")
    valid = {movie["uid"] for _, movie in hits}
    cited = set(re.findall(r"\[(\w+:\d+)\]", answer))
    invalid = sorted(cited - valid)
    uncited = [
        movie["title"]
        for _, movie in hits
        if movie["title"].lower() in answer.lower() and movie["uid"] not in cited
    ]
    report = {"cited": sorted(cited), "invalid": invalid, "uncited": uncited}
    trace.add(**report)
    return report


def critique(answer, context, trace):
    trace.step("Fact-check")
    verdict = ask_llm(
        system_prompt=CRITIC_PROMPT,
        user_input=f"ANSWER:\n{answer}",
        db_output=context,
        quiet=True,
    )
    trace.add(verdict=verdict)
    return verdict.strip()


def show_summary(report, verdict, hits, trace):
    by_uid = {movie["uid"]: movie for _, movie in hits}
    sources = []

    print("\nSources:")
    for uid in report["cited"]:
        movie = by_uid.get(uid)
        if movie is None:
            print(f"  [{uid}] NOT in the retrieved results")
            continue
        print(f"  [{uid}] {movie['title']} <- {movie['file']} ({movie['source_url']})")
        sources.append({"uid": uid, "title": movie["title"], "file": movie["file"]})
    if not report["cited"]:
        print("  none cited")

    citation_check = "citations OK"
    if report["invalid"] or report["uncited"]:
        citation_check = (
            f"citation problems (unknown ids: {report['invalid'] or 'none'}, "
            f"uncited: {report['uncited'] or 'none'})"
        )
    fact_check = "fact-check OK" if verdict.upper().startswith("OK") else f"fact-check: {verdict}"
    print(f"Checks: {citation_check} | {fact_check}")

    trace.add(sources=sources)


def main():
    template = load_template()
    system_prompt = build_system_prompt(template)

    print(f"Loaded: faiss index ({index.ntotal} movies)")

    start_llm()

    print("Ready. Type 'exit' to quit.")
    while True:
        try:
            query = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if query.lower() in {"exit", "quit"}:
            break
        if not query:
            continue

        trace = Trace(query)
        filled, direct = understand(query, template, system_prompt, trace)

        if direct is not None:
            print(f"\n{direct}")
            trace.save()
            continue

        hits = search(filled, trace)

        if not hits:
            print("\nNo matching movies found.")
            trace.save()
            continue

        print(f"Found {len(hits)}: " + "; ".join(
            f"[{m['uid']}] {m['title']} ({year_of(m)})" for _, m in hits
        ))

        context = format_for_llm(hits)
        answer = write_answer(query, context, trace)
        report = verify(answer, hits, trace)

        if report["invalid"]:
            feedback = (
                f"\nYour previous answer cited ids that are not in the results: {report['invalid']}. "
                "Only cite ids that appear in the results."
            )
            answer = write_answer(query, context, trace, feedback)
            report = verify(answer, hits, trace)

        verdict = critique(answer, context, trace)
        show_summary(report, verdict, hits, trace)
        trace.save()


if __name__ == "__main__":
    main()