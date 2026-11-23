"""Turn raw broadcaster records into our records with config/psm.yaml.

The `fields` of a source say which path in the raw record becomes which of
our fields. After mapping, a few fields are cleaned with data/psm/normalize.py.
"""

try:
    from tqdm import tqdm
except ImportError:
    def tqdm(iterable, total=None, desc="", unit="items", **kwargs):
        count = 0
        for item in iterable:
            yield item
            count += 1
            if total and (count % max(1, total // 10) == 0 or count == total):
                print(f"{desc}: {count}/{total} {unit}", flush=True)
            elif not total and count % 50 == 0:
                print(f"{desc}: {count} {unit}", flush=True)

import re

from config import load_yaml
from data.psm import normalize
from data.psm.fetch import PSM, fetch

CLEAN = {
    "title": normalize.text,
    "description": normalize.text,
    "duration": normalize.seconds,
    "genres": normalize.as_list,
    "audio_languages": normalize.languages,
    "subtitle_languages": normalize.languages,
}

OPTIONAL_METADATA = (
    "description", "duration", "genres", "audio_languages", "subtitle_languages",
    "age_rating", "programme_url", "available_until", "season_number", "episode_number",
    "publication_region",
)
LIST_METADATA = {"genres", "audio_languages", "subtitle_languages"}
EPISODE_CODE = re.compile(r"(?i)(?:^|\b)T(\d+)\s*[x×]\s*C(\d+)\b")


def follow(value, path):
    """Follow a dot path. A list on the way is followed into every item."""
    if not path:
        return value
    if isinstance(value, list):
        found = [follow(item, path) for item in value]
        return [x for item in found for x in normalize.as_list(item)]
    if not isinstance(value, dict):
        return None
    key, _, rest = path.partition(".")
    return follow(value.get(key), rest)


def whole_number(value):
    """A season or episode number the broadcaster gives as a number, or None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    return int(text) if text.isdigit() else None


def map_record(raw, fields):
    record = {field: follow(raw, path) for field, path in fields.items()}
    if "season_number" in record or "episode_number" in record:
        # a field mapped to the title (3Cat) holds the title, not a number:
        # keep only real numbers, and read the rest from "T2xC5" in the title
        season = whole_number(record.get("season_number"))
        episode = whole_number(record.get("episode_number"))
        for title in normalize.as_list(record.get("title")):
            match = EPISODE_CODE.search(str(title))
            if not match:
                continue
            season = season if season is not None else int(match.group(1))
            episode = episode if episode is not None else int(match.group(2))
            record["title"] = re.sub(
                r"(?i)^\s*T\d+\s*[x×]\s*C\d+\s*[-–—:]?\s*", "", str(title)
            ).strip() or str(title)
            break
        for field, number in (("season_number", season), ("episode_number", episode)):
            if field in record:
                record[field] = number
    return record


def is_promotional_clip(record):
    """Recognize ARD promo clips from explicit type metadata or promo labels."""
    if str(record.get("content_type") or "").casefold() in {"trailer", "teaser", "promo", "promotion"}:
        return True
    title = normalize.text(record.get("title")) or ""
    return bool(re.match(r"(?i)^\s*(?:trailer|teaser|promo)(?=\s|[:–—-]|$)", title))


def clean(record):
    for field, helper in CLEAN.items():
        if field in record:
            record[field] = helper(record[field])
    return record


def publication_region(source, record):
    """Return a known publication area; do not interpret unknown source values."""
    if source == "3cat":
        geo = record.get("source_geo")
        if isinstance(geo, list):
            geo = geo[0] if len(set(geo)) == 1 else None
        return {"TOTS": "world", "ESPANYA": "ES"}.get(geo)
    # Project policy: ARD's flag means Germany-only if true, worldwide if false.
    if source == "ard":
        if record.get("source_geoblocked") is True:
            return "DE"
        if record.get("source_geoblocked") is False:
            return "world"
    return None


def mark_missing(record):
    """Fill absent shared metadata with an empty value and list it explicitly."""
    for field in OPTIONAL_METADATA:
        record.setdefault(field, [] if field in LIST_METADATA else None)
    record["metadata_missing"] = sorted(
        field for field in OPTIONAL_METADATA
        if record.get(field) is None
        or record.get(field) == ""
        or record.get(field) == []
    )
    return record


def check(source):
    """Every field in the mapping of a source must be in our standard (config/fields.yaml)."""
    unknown = set(PSM[source]["fields"]) - set(load_yaml("fields.yaml")["fields"])
    if unknown:
        raise ValueError(f"{source} maps to fields that are not in config/fields.yaml: {sorted(unknown)}")


def records(source, limit=None, known=(), skipped_groups=None):
    """The ids of the first limit programmes of one source, and our records of the ones not in known."""
    check(source)
    ids, new = [], []
    for programme_id, raw in tqdm(
        fetch(source, limit, known, skipped_groups=skipped_groups),
        total=limit,
        desc=f"Fetching {source}",
        unit="prog",
        mininterval=0.5,
    ):
        ids.append(programme_id)
        if raw is not None:
            record = clean(map_record(raw, PSM[source]["fields"]))
            record["publication_region"] = publication_region(source, record)
            record = mark_missing(record)
            if source == "ard" and is_promotional_clip(record):
                continue
            record["uid"] = f"{source}:{record['id']}"
            record["source"] = source
            new.append(record)
    return ids, new
