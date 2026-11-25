import re
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from config import load_yaml
from data import clock as pipeline_clock

TEMPLATE_FILE = Path(__file__).parent / "movie_query_template.xml"
REGION_GROUPS = load_yaml("psm_ondemand_mappings.yaml").get("region_groups", {})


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
    found = re.match(r"\d{4}", str(text or ""))
    return int(found.group()) if found else None


def to_number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


# The router converts wording in any language to a numeric value and operator.
NUMBER = r"\d+(?:[.,]\d+)?"


def parse_limit(value, default=">="):
    """Parse a canonical numeric limit, rejecting unrecognized natural language."""
    text = str(value or "").strip()
    match = re.fullmatch(rf"\s*(>=|<=|>|<)?\s*({NUMBER})\s*", text)
    if not match:
        return None, None
    return match.group(1) or default, float(match.group(2).replace(",", "."))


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


# "tonight" and "at 20:00" are local times of the broadcasters
LOCAL = ZoneInfo(load_yaml("psm.yaml").get("epg_timezone", "Europe/Berlin"))
# a guide entry without an end is taken to last this long
UNKNOWN_LENGTH = timedelta(hours=1)
# 20:00, 20.15, 20, 8pm, at 20:00, kl. 20.00, klokken 20, um 20 Uhr, a les 20h
CLOCK = re.compile(
    r"^(?:at|kl\.?|klokken|um|a les|à)?\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|h|uhr)?$"
)


def normalize_live_time(value):
    """Normalize clock formats and preserve a relative day attached to a time."""
    text = " ".join(str(value).casefold().split())
    day, separator, clock = text.partition(" ")
    if separator and day in {"today", "tonight", "tomorrow"}:
        normalized = _clock_time(clock, evening=day == "tonight")
        if normalized:
            return f"{day} {normalized}" if day == "tomorrow" else normalized
    return _clock_time(text) or text


def _clock_time(text, *, evening=False):
    compact = re.fullmatch(
        r"(?:(?:at|kl\.?|klokken|um|a les|à)\s+)?([01]\d|2[0-3])([0-5]\d)(?:\s*(?:hours?|hrs?))?",
        text,
    )
    if compact:
        return ":".join(compact.groups())
    match = CLOCK.fullmatch(text)
    if not match:
        return None
    hour, minute = int(match[1]), int(match[2] or 0)
    suffix = match[3]
    if minute > 59 or hour > 23 or (suffix in {"am", "pm"} and not 1 <= hour <= 12):
        return None
    if suffix in {"am", "pm"}:
        hour = hour % 12 + (12 if suffix == "pm" else 0)
    elif evening and 1 <= hour < 12 and not match[1].startswith("0") and suffix is None:
        hour += 12
    return f"{hour:02d}:{minute:02d}"


def live_window(when="now", now=None):
    """Turn FunctionGemma's live value into a time window.

    Returns (start, end) as timezone-aware datetimes: a programme matches when it is on air at some
    moment in [start, end]. start == end is one moment ("now", "20:00").
    "next" gives (now, None): programmes that start after now.

        now, ""          this moment
        next             programmes that start later; the search keeps the first per channel
        today            from now to midnight
        tonight          from 18:00 (or now, if later) to midnight
        tomorrow         all of tomorrow
        20:00, 20, 8pm   that time today
        2026-11-20       that day; 2026-11-20T20:15 that moment
    """
    now = now or pipeline_clock.now()
    local_now = now.astimezone(LOCAL)
    midnight = datetime.combine(local_now.date() + timedelta(days=1), time(), LOCAL)
    text = normalize_live_time(re.sub(r"\s+", " ", str(when or "now")).strip().casefold())

    if text == "now":
        return now, now
    if text == "next":
        return now, None
    if text in ("today", "later", "later today"):
        return now, midnight
    if text in ("tonight", "this evening", "evening"):
        evening = datetime.combine(local_now.date(), time(18), LOCAL)
        return max(now, evening), midnight
    if text == "tomorrow":
        return midnight, midnight + timedelta(days=1)

    day = local_now.date()
    if text.startswith("tomorrow "):
        day += timedelta(days=1)
        text = text.removeprefix("tomorrow ")
    if re.fullmatch(r"\d{2}:\d{2}", text) and _clock_time(text):
        moment = datetime.combine(day, time.fromisoformat(text), LOCAL)
        return moment, moment

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        date = to_time(text)
        if date is None:
            return None
        start = datetime.combine(date.date(), time(), LOCAL)
        return start, start + timedelta(days=1)
    if re.match(r"\d{4}-\d{2}-\d{2}[t ]\d{2}:\d{2}", text):
        try:
            moment = datetime.fromisoformat(text.upper().replace("Z", "+00:00"))
        except ValueError:
            return None
        moment = moment if moment.tzinfo else moment.replace(tzinfo=LOCAL)
        return moment, moment
    return None


def on_air(movie, when="now", now=None):
    """Is this live record on air in the window FunctionGemma asked for?

    Uses start_time and end_time, so the answer is right for the moment of
    the question. Catalogue programmes (no live flag) never match.
    """
    if not movie.get("live"):
        return False
    start = to_time(movie.get("start_time"))
    if start is None:
        return False
    end = to_time(movie.get("end_time")) or start + UNKNOWN_LENGTH
    window = live_window(when, now)
    if window is None:
        return False
    window_start, window_end = window
    if window_end is None:  # next
        return start > window_start
    if window_start == window_end:
        return start <= window_start < end
    return start < window_end and end > window_start


def availability_status(movie, country, now=None):
    """Return available, unavailable, or unknown from the recorded evidence."""
    region = movie.get("publication_region")
    start_raw = movie.get("available_from")
    start = to_time(start_raw) if start_raw else None
    end_raw = movie.get("available_until")
    end = to_time(end_raw) if end_raw else None
    allowed = REGION_GROUPS.get(region, [region])
    if region and region != "world" and str(country).upper() not in allowed:
        return "unavailable"
    if start is not None and start > (now or pipeline_clock.now()):
        return "unavailable"
    if end is not None and end <= (now or pipeline_clock.now()):
        return "unavailable"
    if not region or not end:
        return "unknown"
    return "available"



def matches(movie, spec, value):
    mode = spec.get("mode")
    data = movie.get(spec.get("field"))

    if mode == "availability":
        return availability_status(movie, value) != "unavailable"

    if mode == "live":
        return on_air(movie, value)

    if mode == "source":
        return str(data).casefold() == str(value).casefold()

    if mode == "contains":
        if spec.get("field") in ("audio_languages", "subtitle_languages"):
            values = value if isinstance(value, (list, tuple)) else [value]
            available = data if isinstance(data, (list, tuple)) else [data] if data else []
            return all(str(item).strip().casefold() in {str(part).strip().casefold() for part in available} for item in values)
        if data is None:
            return False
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
            return False
        if year is None:
            return False
        return year >= limit if mode == "year_min" else year <= limit

    if mode in ("min", "max"):
        # the value can carry its own operator (">3", "above 3"); a bare number
        # is a minimum for mode "min" and a maximum for mode "max"
        operator, limit = parse_limit(value, default=">=" if mode == "min" else "<=")
        number = to_number(data)
        if limit is None:
            return False
        if number is None:
            return False
        return compare(number, operator, limit)

    if mode == "max_minutes":
        minutes = to_number(value)
        seconds = to_number(data)
        return (
            minutes is not None and minutes.is_integer()
            and 1 <= minutes <= int(spec.get("maximum", 600))
            and seconds is not None and 0 < seconds <= minutes * 60
        )

    return True


def run_query(index, filled, limit=5, *, counts=None):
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
    if counts is not None:
        counts.update(candidates=len(ranked), matched=len(hits))
    return hits[:limit]
