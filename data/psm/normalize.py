"""Small helpers that clean single values from the broadcasters."""

import html
import re
from urllib.parse import unquote, urlsplit

LANGUAGES = {
    "deu": "de", "ger": "de", "cat": "ca", "spa": "es", "eng": "en",
    "fra": "fr", "fre": "fr", "ita": "it", "por": "pt", "oci": "oc",
    "dan": "da", "nld": "nl", "dut": "nl", "pol": "pl", "tur": "tr",
    # 3Cat media API language ids
    "pu_catala": "ca", "pu_castella": "es", "pu_angles": "en",
    "pu_frances": "fr", "pu_alemany": "de", "pu_italia": "it",
    "pu_portugues": "pt", "pu_aranes": "oc",
}

DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?")


def as_list(value):
    if value is None or value == "":
        return []
    return value if isinstance(value, list) else [value]


def text(value):
    """The first text if there are several, without HTML and extra whitespace."""
    value = as_list(value)
    if not value:
        return None
    value = re.sub(r"<[^>]+>", " ", str(value[0]))
    return " ".join(html.unescape(value).split())


def seconds(value):
    """Duration in whole seconds from ISO 8601 (PT1H2M3S) or plain seconds."""
    if value is None or value == "":
        return None
    value = str(value)
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return int(float(value))
    match = DURATION.fullmatch(value)
    if not match:
        return None
    days, hours, minutes, secs = (float(part or 0) for part in match.groups())
    return int(days * 86400 + hours * 3600 + minutes * 60 + secs)


def languages(values):
    """Language codes as two letters, without duplicates."""
    codes = []
    for value in as_list(values):
        code = LANGUAGES.get(str(value).strip().lower(), str(value).strip().lower())
        if code and code not in codes:
            codes.append(code)
    return codes


def programme_display_title(movie):
    """Give date-only 3Cat episodes useful context from their public link.

    The URL slug is a hint, not authoritative metadata; only use a non-empty
    prefix followed by the exact date, and identify its source in the label.
    """
    title = str(movie.get("title") or "").strip()
    if str(movie.get("source") or "").casefold() != "3cat" or not re.fullmatch(r"\d{2}/\d{2}/\d{4}", title):
        return title
    url = urlsplit(str(movie.get("programme_url") or ""))
    parts = url.path.strip("/").split("/")
    if (url.hostname or "").lower() in {"3cat.cat", "www.3cat.cat"} and len(parts) >= 4 and parts[-2] == "video":
        slug = unquote(parts[-3])
        suffix = "-" + title.replace("/", "")
        if slug.casefold().endswith(suffix) and slug[:-len(suffix)].strip("-"):
            name = slug[:-len(suffix)].replace("-", " ").strip().title()
            return f"{name} (name from link) — {title}"
    return f"Programme name unavailable — {title}"
