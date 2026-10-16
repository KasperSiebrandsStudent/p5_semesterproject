import re

from bm25 import BM25
from llm import ask_llm, start_llm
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
    trace.step("Understand intent: LLM fills the query template")
    raw = ask_llm(system_prompt=system_prompt, user_input=query)
    filled = parse_filled_query(raw, template)

    if not filled:
        print("\nTemplate could not be parsed, using the raw query as keywords.")
        filled = [(template["keywords"], query)]

    parsed = [
        {"field": spec.tag, "mode": spec.get("mode"), "value": value} for spec, value in filled
    ]
    print("\nParsed query:")
    for item in parsed:
        print(f"  {item['field']:<10} [{item['mode']}]  {item['value']}")

    trace.add(llm_output=raw, parsed=parsed)
    return filled


def search(indexes, filled, trace, title):
    trace.step(title)
    per_source = {}
    record = {}

    for name, index in indexes.items():
        hits = run_query(index, filled, RESULTS_PER_SOURCE)
        per_source[name] = hits
        record[name] = [
            {"uid": movie["uid"], "title": movie["title"], "score": round(score, 3)}
            for score, movie in hits
        ]
        print(f"\n{name}: {len(hits)} hit(s)")
        for rank, (score, movie) in enumerate(hits, start=1):
            print(f"  {rank}. [{movie['uid']}] {movie['title']} ({year_of(movie)})  score={score:.2f}")

    trace.add(hits=record)
    return per_source


def relax(filled):
    return [(spec, value) for spec, value in filled if spec.get("mode") == "search"]


def fuse(per_source, trace):
    trace.step("Merge sources (reciprocal rank fusion)")
    print("BM25 scores from different sources are not comparable, so results are merged by rank.")

    entries = []
    for hits in per_source.values():
        for rank, (score, movie) in enumerate(hits, start=1):
            entries.append({"rrf": 1 / (RRF_K + rank), "rank": rank, "score": score, "movie": movie})

    entries.sort(key=lambda entry: entry["rrf"], reverse=True)
    entries = entries[:FINAL_RESULTS]

    print()
    for position, entry in enumerate(entries, start=1):
        movie = entry["movie"]
        print(
            f"  {position}. [{movie['uid']}] {movie['title']} ({year_of(movie)})  "
            f"source rank={entry['rank']}  rrf={entry['rrf']:.4f}"
        )
    if not entries:
        print("  No results from any source.")

    trace.add(
        merged=[
            {"uid": e["movie"]["uid"], "title": e["movie"]["title"], "rrf": round(e["rrf"], 5)}
            for e in entries
        ]
    )
    return entries


def format_for_llm(entries):
    if not entries:
        return "No matching movies were found."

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
    trace.step("Write answer: LLM uses the results only")
    answer = ask_llm(
        system_prompt=ANSWER_PROMPT + feedback,
        user_input=query,
        db_output=context,
    )
    trace.add(answer=answer)
    return answer


def verify(answer, entries, trace):
    trace.step("Check citations (no LLM)")
    valid = {entry["movie"]["uid"] for entry in entries}
    cited = set(re.findall(r"\[(\w+:\d+)\]", answer))
    invalid = sorted(cited - valid)
    uncited = [
        entry["movie"]["title"]
        for entry in entries
        if entry["movie"]["title"].lower() in answer.lower()
        and entry["movie"]["uid"] not in cited
    ]

    print(f"Cited ids:                  {sorted(cited) or 'none'}")
    print(f"Ids not in the results:     {invalid or 'none'}")
    print(f"Mentioned without citation: {uncited or 'none'}")

    report = {"cited": sorted(cited), "invalid": invalid, "uncited": uncited}
    trace.add(**report)
    return report


def critique(answer, context, trace):
    trace.step("Reflect: LLM fact-checks the answer against the results")
    verdict = ask_llm(
        system_prompt=CRITIC_PROMPT,
        user_input=f"ANSWER:\n{answer}",
        db_output=context,
    )
    trace.add(verdict=verdict)


def show_sources(report, entries, trace):
    trace.step("Traceability: where each cited movie came from")
    by_uid = {entry["movie"]["uid"]: entry["movie"] for entry in entries}
    sources = []

    for uid in report["cited"]:
        movie = by_uid.get(uid)
        if movie is None:
            print(f"  [{uid}]  NOT FOUND in retrieved results")
            continue
        print(f"  [{uid}]  {movie['title']}  <-  {movie['file']} (source {movie['source']}, id {movie['id']})")
        sources.append({"uid": uid, "title": movie["title"], "file": movie["file"]})

    if not report["cited"]:
        print("  No citations in the answer.")
    trace.add(sources=sources)


def main():
    template = load_template()
    system_prompt = build_system_prompt(template)

    indexes = {}
    for name in SOURCES:
        movies = load_source(name)
        indexes[name] = BM25(movies)
        print(f"Loaded {name}: {len(movies)} movies from {SOURCES[name]['file'].name}")

    start_llm()

    print("Movie search ready. Type 'exit' to quit.")
    while True:
        query = input("\nYou: ").strip()
        if query.lower() in {"exit", "quit"}:
            break
        if not query:
            continue

        trace = Trace(query)
        filled = understand(query, template, system_prompt, trace)
        per_source = search(indexes, filled, trace, "Search every source")

        if not any(per_source.values()):
            relaxed = relax(filled)
            if len(relaxed) < len(filled):
                per_source = search(indexes, relaxed, trace, "No hits: search again without filters")

        entries = fuse(per_source, trace)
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

        critique(answer, context, trace)
        show_sources(report, entries, trace)
        trace.save()


if __name__ == "__main__":
    main()