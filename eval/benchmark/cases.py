"""Read the CSV of benchmark questions.

Only "question" is required. An empty cell means "not checked", so a row can
test only the routing, only the search or only the answer.

    id                   a unique name for the row (default: its line number)
    question             what the user asks
    language             en, da, de, ca ... (the summary is split by it)
    category             your own group, e.g. title, filters, live, follow-up, result, no-results
    conversation         rows with the same value are the turns of one chat, run in file order
    expected_tool        search_db or llm_answer
    expected_query       the search words the router should give
    expected_filters     field=value; field=value      e.g.  source=ard; max_duration_minutes=30
                         "none" means: no filters at all
    expected_filter_scope all (strict, default) or constraints (search text is not a hard filter)
    expected_titles      programmes that should be found, separated by |
                         a title matches when it is part of a programme title (any case);
                         add =grade (0-3) for graded relevance, e.g.  Tatort=3 | Polizeiruf=1
    expected_no_results  yes: nothing in the catalogue fits, the answer must not recommend anything
    expected_answer      a reference answer, compared by meaning (BGE-M3)
    answer_must_contain  words or phrases the answer must contain, separated by |
    human_label          filled in by hand after a run: correct, partial or wrong
    failure_category     filled in by hand: why it failed (synonym, title, language, metadata ...)
    notes                free text, copied to the results
"""

import csv
import hashlib
import re

from models.response_language import LANGUAGES

COLUMNS = ("id", "question", "language", "response_language", "category", "conversation", "expected_tool", "expected_query", "expected_filter_scope",
           "expected_filters", "expected_titles", "expected_no_results", "expected_answer",
           "answer_must_contain", "human_label", "failure_category", "notes")
TOOLS = ("search_db", "llm_answer")
YES = {"yes", "y", "true", "1", "ja"}
NO = {"no", "n", "false", "0", "nej", ""}


def parse_filters(text):
    """ "source=ard; max_duration_minutes=30" -> {"source": "ard", ...}.

    "none" gives {} (no filters expected); an empty cell gives None (not checked).
    """
    text = (text or "").strip()
    if not text:
        return None
    if text.casefold() == "none":
        return {}
    filters = {}
    for part in re.split(r"[;\n]", text):
        if not part.strip():
            continue
        if "=" not in part:
            raise ValueError(f'filter "{part.strip()}" is not field=value')
        field, value = part.split("=", 1)
        filters[field.strip()] = value.strip()
    return filters


def split_list(text):
    """ "A | B" -> ["A", "B"]."""
    return [item.strip() for item in (text or "").split("|") if item.strip()]


def parse_titles(text):
    """ "Tatort=3 | Polizeiruf" -> {"Tatort": 3, "Polizeiruf": 1}: expected programmes and their relevance."""
    titles = {}
    for item in split_list(text):
        title, _, grade = item.rpartition("=")
        if title and grade.strip().isdigit():
            titles[title.strip()] = int(grade)
        else:
            titles[item] = 1
    return titles


def parse_row(row, line, path):
    """One CSV row as a case, or ValueError naming the line."""
    def fail(message):
        raise ValueError(f"{path} line {line}: {message}")

    tool = row.get("expected_tool", "")
    if tool and tool not in TOOLS:
        fail(f"expected_tool must be one of {TOOLS}, not {tool!r}")
    no_results = row.get("expected_no_results", "").casefold()
    if no_results not in YES | NO:
        fail(f"expected_no_results must be yes or no, not {no_results!r}")
    try:
        filters = parse_filters(row.get("expected_filters"))
    except ValueError as error:
        fail(str(error))
    scope = row.get("expected_filter_scope") or "all"
    if scope not in ("all", "constraints"):
        fail("expected_filter_scope must be all or constraints")
    reply = row.get("response_language", "")
    if reply and reply not in LANGUAGES:
        fail(f"response_language must be one of {sorted(LANGUAGES)} or empty, not {reply!r}")
    titles = parse_titles(row.get("expected_titles"))
    if any(not 0 <= grade <= 3 for grade in titles.values()):
        fail("title grades must be 0 to 3")

    return {
        "id": row.get("id") or f"line{line}",
        "question": row["question"],
        "language": row.get("language") or None,
        # the reply language chosen in the chat; empty: none chosen
        "response_language": reply or None,
        "category": row.get("category") or None,
        "conversation": row.get("conversation") or None,
        "expected_tool": tool or None,
        "expected_query": row.get("expected_query") or None,
        "expected_filters": filters,
        "expected_filter_scope": scope,
        "expected_titles": titles,
        "expected_no_results": no_results in YES if no_results else None,
        "expected_answer": row.get("expected_answer") or None,
        "answer_must_contain": split_list(row.get("answer_must_contain")),
        "human_label": row.get("human_label") or None,
        "failure_category": row.get("failure_category") or None,
        "notes": row.get("notes") or None,
    }


def read_cases(path):
    """All rows of the CSV as cases. A typo fails here, before any model loads."""
    with open(path, newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        columns = reader.fieldnames or ()
        if "question" not in columns:
            raise ValueError(f"{path}: the CSV needs a 'question' column")
        unknown = set(columns) - set(COLUMNS)
        if unknown:
            raise ValueError(f"{path}: unknown columns {sorted(unknown)}; use {list(COLUMNS)}")
        cases = []
        for line, row in enumerate(reader, start=2):  # line 1 is the header
            row = {key: (value or "").strip() for key, value in row.items() if key}
            if row.get("question"):
                cases.append(parse_row(row, line, path))

    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: the ids must be unique")
    return cases


def conversations(cases):
    """Group the cases into chats. A row without a conversation is a chat of its own."""
    chats, by_name = [], {}
    for case in cases:
        name = case["conversation"]
        if name is None:
            chats.append([case])
        elif name in by_name:
            by_name[name].append(case)
        else:
            by_name[name] = [case]
            chats.append(by_name[name])
    return chats


def file_hash(path):
    """sha256 of the CSV, so a result can be traced to the exact questions."""
    with open(path, "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()
