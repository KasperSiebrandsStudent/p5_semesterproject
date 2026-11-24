"""Turn raw broadcaster records into our records with config/psm_ondemand_mappings.yaml.

The YAML mappings say which path in the raw record becomes which of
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
from datetime import datetime, timezone

from config import load_yaml
from data.psm import normalize
from data.psm.fetch import PSM, fetch

REGIONS = load_yaml("psm_ondemand_mappings.yaml").get("regions", {})

CLEAN = {
    "title": normalize.text,
    "description": normalize.text,
    "duration": normalize.seconds,
    "genres": normalize.as_list,
    "audio_languages": normalize.languages,
    "subtitle_languages": normalize.languages,
    "cast": normalize.as_list,
    "director": normalize.as_list,
    "keywords": normalize.as_list,
}

OPTIONAL_METADATA = (
    "description", "duration", "genres", "audio_languages", "subtitle_languages",
    "age_rating", "programme_url", "available_until", "season_number", "episode_number",
    "publication_region", "content_type", "subtitles_available", "available_from",
    "cast", "director", "keywords",
)
LIST_METADATA = {"genres", "audio_languages", "subtitle_languages", "cast", "director", "keywords"}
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
    # Null entries in the YAML make gaps visible without mapping the whole record.
    record = {field: follow(raw, path) for field, path in fields.items() if path is not None}
    if "season_number" in record or "episode_number" in record:
        season_value = record.get("season_number")
        if fields.get("season_number") == "media.informacio.temporada.idName":
            code = re.fullmatch(r"PUTEMP_(\d+)", str(season_value))
            season_value = code.group(1) if code else None
        season = whole_number(season_value)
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
    if record.get("subtitle_languages"):
        record["subtitles_available"] = True
    return record


def publication_region(source, record):
    """Return a known publication area; do not interpret unknown source values."""
    config = REGIONS.get(source, {})
    geo = record.get(config.get("field"))
    if isinstance(geo, list):
        geo = geo[0] if geo and all(value == geo[0] for value in geo) else None
    if geo is None or isinstance(geo, (dict, list)):
        return None
    return config.get("values", {}).get(geo)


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
            fields = PSM[source]["fields"]
            original = map_record(raw, fields)
            source_values = {field: value for field, path in fields.items() if path is not None
                             and (value := follow(raw, path)) is not None}
            record = clean(original)
            record["publication_region"] = publication_region(source, record)
            record = mark_missing(record)
            if source == "ard" and is_promotional_clip(record):
                continue
            record["uid"] = f"{source}:{record['id']}"
            record["source"] = source
            record["observed_at"] = datetime.now(timezone.utc).isoformat()
            record["source_values"] = source_values
            record["generated_text"] = False
            new.append(record)
    return ids, new
