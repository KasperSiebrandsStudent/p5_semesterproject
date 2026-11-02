import re

from bm25 import BM25
from models.generation import generate_llm_answer as ask_llm, start_llm
from query_builder import build_system_prompt, load_template, parse_filled_query, run_query
from sources import SOURCES, load_source
from tracing import Trace

RESULTS_PER_SOURCE = 5
FINAL_RESULTS = 5
RRF_K = 60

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
    return movie["releaseDate"][:4] or "?"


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


def hits_record(per_source):
    return {
        name: [
            {"uid": movie["uid"], "title": movie["title"], "score": round(score, 3)}
            for score, movie in hits
        ]
        for name, hits in per_source.items()
    }


def search(indexes, filled, trace):
    trace.step("Search every source")
    per_source = {name: run_query(index, filled, RESULTS_PER_SOURCE) for name, index in indexes.items()}

    if not any(per_source.values()):
        relaxed = [(spec, value) for spec, value in filled if spec.get("mode") == "search"]
        if len(relaxed) < len(filled):
            print("No hits with the filters, searching again without them.")
            per_source = {
                name: run_query(index, relaxed, RESULTS_PER_SOURCE) for name, index in indexes.items()
            }

    trace.add(hits=hits_record(per_source))
    return per_source


def fuse(per_source, trace):
    """BM25 scores from different sources are not comparable, so merge by rank (RRF)."""
    trace.step("Merge sources")
    entries = []
    for hits in per_source.values():
        for rank, (score, movie) in enumerate(hits, start=1):
            entries.append({"rrf": 1 / (RRF_K + rank), "rank": rank, "score": score, "movie": movie})

    entries.sort(key=lambda entry: entry["rrf"], reverse=True)
    entries = entries[:FINAL_RESULTS]

    trace.add(
        merged=[
            {"uid": e["movie"]["uid"], "title": e["movie"]["title"], "rrf": round(e["rrf"], 5)}
            for e in entries
        ]
    )
    return entries


def format_for_llm(entries):
    lines = []
    for entry in entries:
        movie = entry["movie"]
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


def verify(answer, entries, trace):
    trace.step("Check citations")
    valid = {entry["movie"]["uid"] for entry in entries}
    cited = set(re.findall(r"\[(\w+:\d+)\]", answer))
    invalid = sorted(cited - valid)
    uncited = [
        entry["movie"]["title"]
        for entry in entries
        if entry["movie"]["title"].lower() in answer.lower()
        and entry["movie"]["uid"] not in cited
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


def show_summary(report, verdict, entries, trace):
    by_uid = {entry["movie"]["uid"]: entry["movie"] for entry in entries}
    sources = []

    print("\nSources:")
    for uid in report["cited"]:
        movie = by_uid.get(uid)
        if movie is None:
            print(f"  [{uid}] NOT in the retrieved results")
            continue
        print(f"  [{uid}] {movie['title']} <- {movie['file']}")
        sources.append({"uid": uid, "title": movie["title"], "file": movie["file"]})
    if not report["cited"]:
        print("  none cited")

    citation_check = "citations OK"
    if report["invalid"] or report["uncited"]:
        citation_check = f"citation problems (unknown ids: {report['invalid'] or 'none'}, uncited: {report['uncited'] or 'none'})"
    fact_check = "fact-check OK" if verdict.upper().startswith("OK") else f"fact-check: {verdict}"
    print(f"Checks: {citation_check} | {fact_check}")

    trace.add(sources=sources)


def main():
    template = load_template()
    system_prompt = build_system_prompt(template)

    indexes = {name: BM25(load_source(name)) for name in SOURCES}
    print("Loaded: " + ", ".join(f"{name} ({len(index.movies)} movies)" for name, index in indexes.items()))

    start_llm()

    print("Ready. Type 'exit' to quit.")
    while True:
        query = input("\nYou: ").strip()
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

        per_source = search(indexes, filled, trace)
        entries = fuse(per_source, trace)

        if not entries:
            print("\nNo matching movies found.")
            trace.save()
            continue

        print(f"Found {len(entries)}: " + "; ".join(
            f"[{e['movie']['uid']}] {e['movie']['title']} ({year_of(e['movie'])})" for e in entries
        ))

        context = format_for_llm(entries)
        answer = write_answer(query, context, trace)
        report = verify(answer, entries, trace)

        if report["invalid"]:
            feedback = (
                f"\nYour previous answer cited ids that are not in the results: {report['invalid']}. "
                "Only cite ids that appear in the results."
            )
            answer = write_answer(query, context, trace, feedback)
            report = verify(answer, entries, trace)

        verdict = critique(answer, context, trace)
        show_summary(report, verdict, entries, trace)
        trace.save()


if __name__ == "__main__":
    main()