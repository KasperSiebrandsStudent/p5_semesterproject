"""Create a portable snapshot from the chosen JSONL and its existing schema.

Source files are read-only. No harvesting, normalization or old pipeline is run.
"""
import argparse
import json
import shutil
from collections import Counter
from pathlib import Path

from data.minio_store import ROOT, sha256, dataset_name
from datetime import datetime, timezone
from data.psm import read_catalogue


def prepare(source, schema, output):
    from jsonschema import Draft202012Validator
    source, schema, output = Path(source), Path(schema), Path(output)
    validator = Draft202012Validator(json.loads(schema.read_text(encoding="utf-8")))
    counts = Counter()
    with source.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            errors = list(validator.iter_errors(record))
            if errors:
                raise ValueError(f"Schema validation failed at line {line_number}: {errors[0].message}")
            counts[record["source_psm"]] += 1
    read_catalogue(source)  # Check unique IDs, VOD scope and source identities too.
    output.mkdir(parents=True, exist_ok=True)
    for origin, name in ((source, "catalogue.jsonl"), (schema, "schema.json")):
        target = output / name
        if origin.resolve() == target.resolve():
            raise ValueError("Output must differ from source files")
        shutil.copyfile(origin, target)
    # This complete folder can also be uploaded through the MinIO console.
    manifest = {
        "schema_version": 1, "dataset": dataset_name(), "catalog_format": "psm-jsonl",
        "created_at": datetime.now(timezone.utc).isoformat(), "counts": dict(counts),
        "files": {name: {"sha256": sha256(output / name), "size": (output / name).stat().st_size}
                  for name in ("catalogue.jsonl", "schema.json")},
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({"counts": dict(counts), "catalogue_sha256": sha256(output / "catalogue.jsonl"),
                      "output": str(output)}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--schema", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "psm")
    args = parser.parse_args()
    prepare(args.source, args.schema, args.output)


if __name__ == "__main__":
    main()
