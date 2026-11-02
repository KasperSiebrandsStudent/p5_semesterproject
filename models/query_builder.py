import re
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
        return float(text)
    except (TypeError, ValueError):
        return None


def matches(movie, spec, value):
    mode = spec.get("mode")
    data = movie.get(spec.get("field"), "") or ""

    if mode == "contains":
        return value.lower() in data.lower()

    if mode in ("year_min", "year_max"):
        limit, year = to_number(value), to_year(data)
        if limit is None:
            return True
        if year is None:
            return False
        return year >= limit if mode == "year_min" else year <= limit

    if mode in ("min", "max"):
        limit, number = to_number(value), to_number(data)
        if limit is None:
            return True
        if number is None:
            return False
        return number >= limit if mode == "min" else number <= limit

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
