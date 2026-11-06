import re
from pathlib import Path
from xml.etree import ElementTree as ET
from data.catalogs import catalog_format
import math

TEMPLATE_FILE = Path(__file__).parent / "movie_query_template.xml"


def load_template(path=None):
    if path is None:
        path = (Path(__file__).parent / "programme_query_template.xml"
                if catalog_format() == "psm-jsonl" else TEMPLATE_FILE)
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
        "Repeat a tag if there are several values. Output only the filled <movieQuery> XML, nothing else.\n"
        "B) Anything else (greetings, questions about you, small talk, general questions): "
        "answer directly in one or two plain sentences. Never output XML and never name movies from memory.\n\n"
        f"<movieQuery>\n{skeleton}\n</movieQuery>\n\n"
        f"Fields:\n{descriptions}\n\n"
        "Example request: a movie about a sinking ship with Tom Cruise\n"
        "<movieQuery>\n"
        "  <keywords>sinking ship ocean disaster rescue</keywords>\n"
        "  <actor>Tom Cruise</actor>\n"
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
        number = float(text)
        return number if math.isfinite(number) else None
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


def matches(movie, spec, value):
    mode = spec.get("mode")
    data = movie.get(spec.get("field"))

    if mode == "equals":
        return data is not None and str(data).casefold() == str(value).casefold()
    if mode == "list_contains":
        return isinstance(data, list) and str(value).casefold() in {str(item).casefold() for item in data}
    if mode == "max_minutes":
        duration, limit = to_number(data), to_number(value)
        return duration is not None and limit is not None and limit >= 0 and duration <= limit * 60

    if mode == "contains":
        return value.lower() in str(data or "").lower()

    if mode in ("year_min", "year_max"):
        limit, year = to_number(value), to_year(data)
        if limit is None:
            return catalog_format() != "psm-jsonl"
        if year is None:
            return False
        return year >= limit if mode == "year_min" else year <= limit

    if mode in ("min", "max"):
        # the value can carry its own operator (">3", "above 3"); a bare number
        # is a minimum for mode "min" and a maximum for mode "max"
        operator, limit = parse_limit(value, default=">=" if mode == "min" else "<=")
        number = to_number(data)
        if limit is None:
            return catalog_format() != "psm-jsonl"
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
            ((to_number(movie.get("rating")) or 0.0, movie) for movie in index.movies),
            key=lambda pair: pair[0],
            reverse=True,
        )

    hits = [
        (score, movie)
        for score, movie in ranked
        if all(matches(movie, spec, value) for spec, value in filters)
    ]
    return hits[:limit]
