import re
from difflib import get_close_matches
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
        "You convert a movie request into a structured search query.\n"
        "Fill in this XML template. Only include the tags the user's request actually needs; "
        "leave out all others. Repeat a tag if there are several values.\n\n"
        "Use only the exact tag names listed below. Use <actor>, never <actors>.\n"
        "Copy people's full names exactly from the request, without correcting or translating them.\n"
        "The catalogue's plot descriptions, genres and keywords are in English. "
        "Translate search keywords and genres into English even when the request is Danish.\n\n"
        f"<movieQuery>\n{skeleton}\n</movieQuery>\n\n"
        f"Fields:\n{descriptions}\n\n"
        "Output only the filled <movieQuery> XML, nothing else.\n\n"
        "Example request: a movie about a sinking ship with Tom Cruise\n"
        "<movieQuery>\n"
        "  <keywords>sinking ship ocean disaster rescue</keywords>\n"
        "  <actor>Tom Cruise</actor>\n"
        "</movieQuery>\n\n"
        "Example request: Find en science fiction-film med Tom Hanks om en rumrejse\n"
        "<movieQuery>\n"
        "  <keywords>space travel spaceship</keywords>\n"
        "  <actor>Tom Hanks</actor>\n"
        "  <genre>Science Fiction</genre>\n"
        "</movieQuery>"
    )


def parse_filled_query(llm_output, template, user_input=""):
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
        # Ret kun små LLM-staveændringer til et navn, som faktisk står i spørgsmålet.
        if node.tag == "actor" and user_input and value.lower() not in user_input.lower():
            words = re.findall(r"[\w'-]+", user_input)
            name_length = len(value.split())
            candidates = [" ".join(words[i:i + name_length]) for i in range(len(words) - name_length + 1)]
            matches = get_close_matches(value.lower(), [name.lower() for name in candidates], n=1, cutoff=0.9)
            if matches:
                value = next(name for name in candidates if name.lower() == matches[0])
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
