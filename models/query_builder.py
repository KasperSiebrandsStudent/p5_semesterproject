import re
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

TEMPLATE_FILE = Path(__file__).parent / "movie_query_template.xml"


def load_template(path=TEMPLATE_FILE):
    root = ET.parse(path).getroot()
    return {spec.tag: spec for spec in root}


def build_system_prompt(template):
    skeleton = "\n".join(f"  <{tag}></{tag}>" for tag in template)
    descriptions = "\n".join(
        f"- <{tag}>: {spec.get('hint', '')}" for tag, spec in template.items()
    )
    return (
        "You are a friendly movie assistant. First decide what the user wants.\n\n"
        "A) They want movie recommendations or a movie search: fill in the XML template below. "
        "Only include the tags the request actually needs; leave out all others. "
        "If they name a broadcaster or catalogue organization, include its source tag "
        "so retrieval searches only that organization's index. "
        "Repeat a tag if there are several values. Output only the filled <movieQuery> XML, nothing else.\n"
        "B) Anything else (greetings, questions about you, small talk, general questions): "
        "answer directly in one or two plain sentences. Never output XML and never name movies from memory.\n\n"
        f"<movieQuery>\n{skeleton}\n</movieQuery>\n\n"
        f"Fields:\n{descriptions}\n\n"
        "Example request: a movie about a sinking ship with Tom Cruise\n"
        "<movieQuery>\n"
        "  <keywords>sinking ship ocean disaster rescue</keywords>\n"
        "  <cast>Tom Cruise</cast>\n"
        "</movieQuery>\n\n"
        "Example request: who are you\n"
        "I'm a movie assistant. Ask me for recommendations and I'll search the catalogue for you."
    )


def parse_filled_query(llm_output, template):
    match = re.search(r"<movieQuery>.*?</movieQuery>", llm_output, re.DOTALL)
    if not match:
        return []
    try:
        root = ET.fromstring(match.group(0))
    except ET.ParseError:
        return []

    filled = []
    for node in root:
        spec = template.get(node.tag)
        value = (node.text or "").strip()
        if spec is not None and value:
            filled.append((spec, value))
    return filled


def to_year(text):
    found = re.match(r"\d{4}", text or "")
    return int(found.group()) if found else None


def to_number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


# Words for a numeric limit, e.g. "above 3" or "at least 3.5", mapped to an operator.
LIMIT_WORDS = {
    ">=": r"at least|minimum(?: of)?|min|no less than|or more|or higher|>=",
    "<=": r"at most|maximum(?: of)?|max|no more than|or less|or lower|<=",
    ">": r"above|over|greater than|more than|higher than|better than|>",
    "<": r"below|under|less than|lower than|worse than|<",
}
NUMBER = r"\d+(?:[.,]\d+)?"


def parse_limit(value, default=">="):
    """Turn a limit like '>3', 'above 3', 'at least 3.5' or '3' into (operator, number).

    A bare number uses the default operator. Returns (None, None) if there is no number.
    """
    text = str(value or "").strip().lower()
    number = re.search(NUMBER, text)
    if not number:
        return None, None
    for operator, words in LIMIT_WORDS.items():
        if re.search(rf"(?<![<>])(?:{words})(?![=])", text.replace(number.group(), " ")):
            return operator, float(number.group().replace(",", "."))
    return default, float(number.group().replace(",", "."))


def compare(number, operator, limit):
    if operator == ">":
        return number > limit
    if operator == ">=":
        return number >= limit
    if operator == "<":
        return number < limit
    return number <= limit


def to_time(text):
    """Parse an ISO 8601 time such as 2026-11-17T14:00:00Z, or None."""
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def on_air(movie, when="now", now=None):
    """Is this live record on air now, or the next one to start?

    Uses start_time and end_time rather than the stored running_state, which
    is only true for the moment the database was built.
    """
    if not movie.get("live"):
        return False
    start = to_time(movie.get("start_time"))
    end = to_time(movie.get("end_time") or movie.get("available_until"))
    if start is None:
        return False
    now = now or datetime.now(timezone.utc)
    if str(when).strip().casefold() == "next":
        return start > now
    return start <= now and (end is None or now < end)


def matches(movie, spec, value):
    mode = spec.get("mode")
    data = movie.get(spec.get("field"), "") or ""

    if mode == "live":
        return on_air(movie, value)

    if mode == "source":
        return str(data).casefold() == str(value).casefold()

    if mode == "contains":
        if isinstance(value, (list, tuple)):
            return all(
                any(str(item).casefold() in str(part).casefold() for part in data)
                if isinstance(data, (list, tuple))
                else str(item).casefold() in str(data).casefold()
                for item in value
            )
        if isinstance(data, (list, tuple)):
            return any(str(value).casefold() in str(part).casefold() for part in data)
        return str(value).casefold() in str(data).casefold()

    if mode in ("year_min", "year_max"):
        limit, year = to_number(value), to_year(data)
        if limit is None:
            return True
        if year is None:
            return False
        return year >= limit if mode == "year_min" else year <= limit

    if mode in ("min", "max"):
        # the value can carry its own operator (">3", "above 3"); a bare number
        # is a minimum for mode "min" and a maximum for mode "max"
        operator, limit = parse_limit(value, default=">=" if mode == "min" else "<=")
        number = to_number(data)
        if limit is None:
            return True
        if number is None:
            return False
        return compare(number, operator, limit)

    return True


def run_query(index, filled, limit=5):
    search_text = " ".join(value for spec, value in filled if spec.get("mode") == "search")
    filters = [(spec, value) for spec, value in filled if spec.get("mode") != "search"]

    if search_text:
        ranked = index.search(search_text, limit=len(index.movies))
    else:
        ranked = sorted(
            ((to_number(movie["rating"]) or 0.0, movie) for movie in index.movies),
            key=lambda pair: pair[0],
            reverse=True,
        )

    hits = [
        (score, movie)
        for score, movie in ranked
        if all(matches(movie, spec, value) for spec, value in filters)
    ]
    return hits[:limit]
