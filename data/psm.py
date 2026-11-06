"""Read the existing normalized VOD contract without guessing missing metadata."""
import json
from pathlib import Path

PROVIDERS = ("3cat", "ard")


def read_catalogue(path):
    path = Path(path)
    validator = None
    if (path.parent / "schema.json").exists():
        from jsonschema import Draft202012Validator
        validator = Draft202012Validator(json.loads((path.parent / "schema.json").read_text(encoding="utf-8")))
    seen = set()
    records = {provider: [] for provider in PROVIDERS}
    with Path(path).open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            if validator is not None:
                validator.validate(record)
            identifier = record.get("id")
            provider = record.get("source_psm")
            if (not isinstance(identifier, str) or not identifier or identifier in seen
                    or provider not in records or record.get("content_scope") != "vod"
                    or record.get("recommendation_eligible") is not True):
                raise ValueError(f"Invalid identity, source or scope at line {line_number}")
            seen.add(identifier)
            # Preserve all source fields, including raw/provenance. Only these
            # internal aliases are added; full IDs and null/list types survive.
            record = dict(record, uid=identifier, source=provider, file=Path(path).name)
            records[provider].append(record)
    if not all(records.values()):
        raise ValueError("Expected non-empty 3Cat and ARD catalogues")
    return records
