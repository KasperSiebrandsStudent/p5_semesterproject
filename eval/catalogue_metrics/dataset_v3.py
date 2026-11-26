"""Generate the bilingual 200-question benchmark.

The source file contains 100 questions and their catalogue evidence. Templates
below add direct questions, search variants and follow-up turns. Run:

    python -m eval.catalogue_metrics.dataset_v3

The CSV is a fixed template. The benchmark dates live questions and freezes the
corresponding programme guides when a run starts.
"""

import csv
import json
import random
from pathlib import Path

CASES_DIR = Path(__file__).resolve().parents[1] / "cases"
SOURCE_FILE = CASES_DIR / "catalogue_200_sources.json"
OUTPUT_FILE = CASES_DIR / "catalogue_bilingual_200_v3.csv"
SEED = 42
LANGUAGES = ("da", "en")
SOURCES = ("ARD", "3CAT", "ZDF")
MISSING_TITLES = (
    ("ARD", "The Lantern in the Marble Orchard"),
    ("ARD", "The Clockmaker of the Silent Lagoon"),
    ("3CAT", "The Cartographer of the Glass Forest"),
    ("3CAT", "The Midnight Tram to Silver Harbor"),
    ("ZDF", "The Gardener of the Distant Moon"),
)
REPLACED_TITLE_NUMBERS = {6, 7, 11, 12, 13}
COLUMNS = (
    "id", "question", "language", "response_language", "category", "conversation",
    "expected_tool", "expected_query", "expected_filter_scope", "expected_filters", "expected_titles",
    "expected_no_results", "expected_answer", "answer_must_contain", "human_label",
    "failure_category", "notes",
)

# Danish and English versions of each direct question.
DIRECT_QUESTIONS = [
    ("Forklar, hvad et afsnitsnummer fortæller om en tv-serie.", "Explain what an episode number tells us about a TV series."),
    ("Hvorfor kan en film have mere end ét lydspor?", "Why can a film have more than one audio track?"),
    ("Hvordan adskiller dubbing sig fra undertekster?", "How does dubbing differ from subtitles?"),
    ("Hvad fortæller en tv-guides start- og sluttid om en udsendelse?", "What do a TV guide’s start and end times tell us about a programme?"),
    ("Hvad kan du hjælpe mig med?", "What can you help me with?"),
    ("Hvordan stiller jeg et godt spørgsmål her?", "How should I ask a good question here?"),
    ("Hvad betyder streaming?", "What does streaming mean?"),
    ("Hvad betyder undertekster?", "What are subtitles?"),
    ("Hvad er forskellen på live-tv og on demand?", "What is the difference between live TV and on-demand viewing?"),
    ("Hvad betyder en udsendelses varighed?", "What does a programme’s duration mean?"),
    ("Hvad er et tv-program?", "What is a TV programme?"),
    ("Hvad betyder originalsprog?", "What does original language mean?"),
    ("Forklar kort, hvad en dokumentar er.", "Briefly explain what a documentary is."),
    ("Hvad er forskellen på en film og en serie?", "What is the difference between a film and a series?"),
    ("Hvordan kan jeg gøre en søgning mere præcis?", "How can I make a search more specific?"),
]


def row(**values):
    """Make a CSV row, leaving unspecified reference labels blank."""
    values.setdefault("expected_filter_scope", "constraints" if values.get("expected_tool") == "search_db" else "all")
    return {column: values.get(column, "") for column in COLUMNS}


def direct_questions():
    """Thirty direct-answer questions: 15 bilingual pairs."""
    questions = []
    for number, pair in enumerate(DIRECT_QUESTIONS, 1):
        for language, text in zip(LANGUAGES, pair):
            questions.append(row(
                id=f"catalogue-v3-direct-{number:02d}-{language}", question=text,
                language=language, response_language=language, category="direct",
                expected_tool="llm_answer",
                notes="Direct request; judge usefulness and factual accuracy by hand.",
            ))
    return questions


def on_demand_questions(targets, source_questions):
    """Select five evidenced programmes per broadcaster with a fixed seed."""
    rng = random.Random(SEED)
    selected = []
    for source in SOURCES:
        candidates = [t for t in targets if t["kind"] == "vod" and t["source"] == source]
        selected.extend(rng.sample(candidates, 5))

    reference = {question["id"]: question for question in source_questions}
    questions = []
    for number, target in enumerate(selected, 1):
        if number in REPLACED_TITLE_NUMBERS:
            continue
        title, source = target["record"]["title"], target["source"]
        expected_titles = reference[target["target_id"] + "-en"]["expected_titles"]
        for language in LANGUAGES:
            text = f"Find {title} på {source}." if language == "da" else f"Find {title} on {source}."
            # The first five searches are the opening turns of follow-up chats.
            conversation = f"v3-followup-{number:02d}-{language}" if number <= 5 else ""
            questions.append(row(
                id=f"catalogue-v3-vod-{number:02d}-{language}", question=text,
                language=language, response_language=language, category="title_lookup",
                conversation=conversation, expected_tool="search_db", expected_filters=f"source={source}",
                expected_titles=expected_titles,
                notes=f"Evidence target={target['target_id']}; catalogue snapshot must match.",
            ))
    return questions


def missing_title_questions():
    """Five invented titles, each asked in Danish and English."""
    questions = []
    for number, (source, title) in enumerate(MISSING_TITLES, 1):
        for language in LANGUAGES:
            question = (f'Jeg vil gerne se "{title}" på {source}.' if language == "da"
                        else f'I would like to watch "{title}" on {source}.')
            questions.append(row(
                id=f"catalogue-v3-missing-{number:02d}-{language}", question=question,
                language=language, response_language=language, category="no_results",
                expected_tool="search_db", expected_filters=f"source={source}",
                expected_no_results="yes",
                notes="Invented title; verify its absence in the frozen source catalogue before scoring.",
            ))
    return questions


def live_questions(targets, source_questions):
    """Create 15 bilingual channel/time requests from the evidenced guide cases."""
    live_targets = [target for target in targets if target["kind"] == "live"]
    reference = {question["id"]: question for question in source_questions}
    questions = []
    for number, target in enumerate(live_targets + live_targets[:1], 1):
        example = reference[target["target_id"] + "-en"]
        filters = dict(part.strip().split("=", 1) for part in example["expected_filters"].split(";"))
        stamp, channel, source = filters["live"], filters["channel"], target["source"]
        time = stamp.split("T", 1)[1]
        for language in LANGUAGES:
            if language == "da":
                text = f"Hvilken udsendelse er på {channel} fra {source} den 25. november 2026 kl. {time}?"
                extra = " Angiv også start- og sluttid."
            else:
                text = f"Which programme is on {source} channel {channel} on 25 November 2026 at {time}?"
                extra = " Also give the start and end times."
            if number == 15:
                text += extra
            questions.append(row(
                id=f"catalogue-v3-live-{number:02d}-{language}", question=text,
                language=language, response_language=language, category="live", expected_tool="search_db",
                expected_filters=f"source={source}; channel={channel}; live={stamp}",
                notes="Live event identity must be checked against the guide saved with the run.",
            ))
    return questions


def followup_questions():
    """Ten result-explanation turns paired with the first five searches."""
    questions = []
    for number in range(1, 6):
        for language in LANGUAGES:
            text = ("Hvorfor er det første resultat relevant for min søgning?" if language == "da"
                    else "Why is the first result relevant to my search?")
            questions.append(row(
                id=f"catalogue-v3-followup-{number:02d}-{language}", question=text,
                language=language, response_language=language, category="result",
                conversation=f"v3-followup-{number:02d}-{language}", expected_tool="llm_answer",
                notes="Judge against the actual first result and saved search details; the search may return no result.",
            ))
    return questions


def generate(source):
    """Build and validate the complete dataset without writing any files."""
    original = source["questions"]
    targets = source["targets"]
    questions = ([row(**question) for question in original] + direct_questions()
                 + on_demand_questions(targets, original) + missing_title_questions() + live_questions(targets, original)
                 + followup_questions())
    if len(questions) != 200 or len({q["id"] for q in questions}) != 200:
        raise ValueError("The benchmark must contain 200 questions with unique IDs")
    return questions


def main(output=None):
    source = json.loads(SOURCE_FILE.read_text(encoding="utf-8"))
    questions = generate(source)
    output = Path(output) if output is not None else OUTPUT_FILE
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(questions)


if __name__ == "__main__":
    main()
