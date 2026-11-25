"""Validate/export the three-provider VOD + dated-live question set, offline.

No model calls, guide refresh, database opens or application configuration changes.
python -m eval.catalogue_metrics.dataset_v2 --export-csv
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import csv
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from eval.catalogue_metrics.checks import display_title, normalized

DEFAULT = Path(__file__).resolve().parents[1] / "cases/catalogue_bilingual_100_v2.json"
VOD_FIELDS = ["description", "duration", "audio_languages", "subtitle_languages", "programme_url"]
LIVE_FIELDS = VOD_FIELDS + ["id", "channel", "start_time", "end_time", "live"]


def digest(record, fields):
    data = {field: record.get(field) for field in fields}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def moment(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return result if result.tzinfo else result.replace(tzinfo=ZoneInfo("Europe/Berlin"))


def validate(data):
    """Check all gold constraints against the saved source records, never model output."""
    def require(condition, message):
        if not condition:
            raise ValueError(message)

    cases, targets = data["cases"], data["targets"]
    require(len(cases) == data["question_count"] == 100, "Expected 100 questions")
    require(len(targets) == data["pair_count"] == 50, "Expected 50 targets/pairs")
    require(len({c["id"] for c in cases}) == 100, "Duplicate case IDs")
    require(len({t["target_id"] for t in targets}) == 50, "Duplicate target IDs")
    require(Counter(t["source"] for t in targets if t["kind"] == "vod") ==
            {"ARD": 12, "3CAT": 12, "ZDF": 12}, "Expected 12 VOD pairs per provider")
    require(sum(t["kind"] == "live" for t in targets) == 14, "Expected 14 live pairs")
    by_id = {t["target_id"]: t for t in targets}
    pairs = defaultdict(list)
    for target in targets:
        record, fields = target["record"], target["evidence_fields"]
        require(fields == (LIVE_FIELDS if target["kind"] == "live" else VOD_FIELDS), "Unexpected evidence fields")
        require(digest(record, fields) == target["evidence_sha256"], "Changed evidence: " + target["target_id"])
        require(str(record["source"]).upper() == target["source"], "Source does not match evidence")
        require(record["title"] == target["snapshot_title"], "Title does not match evidence")
        require(bool(target.get("source_id")), "Missing source identity")
        require(bool(record.get("live")) == (target["kind"] == "live"), "Wrong catalogue kind")
        if target["kind"] == "live":
            require(moment(record["start_time"]) < moment(record["end_time"]), "Invalid airing interval")
    for case in cases:
        require(case["target_id"] in by_id, "Unknown target")
        target = by_id[case["target_id"]]
        record, expected = target["record"], case["expected"]
        filters = expected["filters"]
        require(case["pair_id"] == case["target_id"], "Pair and target differ")
        require(expected["tool"] == "search_db", "All cases in this set require search")
        require(filters.get("source") == target["source"], "Wrong source constraint")
        for key, field in [("audio_language", "audio_languages"), ("subtitle_language", "subtitle_languages")]:
            if key in filters:
                require(filters[key] in (record.get(field) or []), "Unsupported language gold: " + case["id"])
        if "max_duration_minutes" in filters:
            require(0 < record["duration"] <= filters["max_duration_minutes"] * 60, "Unsupported duration gold")
        if target["kind"] == "live":
            require(case["category"] == "live", "Live must be reported separately")
            require(filters.get("channel") == record["channel"], "Wrong live channel")
            require("live" in filters and filters["live"].startswith("2026-"), "Live gold needs explicit date/time")
            require(moment(record["start_time"]) <= moment(filters["live"]) < moment(record["end_time"]),
                    "Live target is not on air at the requested time")
        else:
            require("live" not in filters and case["category"] != "live", "VOD must not become live")
        if expected.get("title"):
            require(normalized(expected["title"]) in normalized(display_title(record["title"])), "Unsupported title gold")
        pairs[case["pair_id"]].append(case)
    require(len(pairs) == 50, "Expected 50 bilingual pairs")
    for pair_id, pair in pairs.items():
        require(len(pair) == 2 and {c["language"] for c in pair} == {"da", "en"}, "Incomplete pair: " + pair_id)
        require(pair[0]["expected"] == pair[1]["expected"], "Different bilingual gold: " + pair_id)
    return {"questions": len(cases), "pairs": len(pairs), "vod_pairs": 36, "live_pairs": 14,
            "provider_pairs": dict(Counter(t["source"] for t in targets))}


def resolve(target, records):
    """Snapshot-scoped identity: never equate an airing or generic title by UID alone."""
    matches = [record for record in records
               if str(record.get("source", "")).upper() == target["source"]
               and normalized(display_title(record.get("title"))) == normalized(display_title(target["snapshot_title"]))
               and digest(record, target["evidence_fields"]) == target["evidence_sha256"]]
    return {"status": "verified" if len(matches) == 1 else "absent_or_changed" if not matches else "ambiguous",
            "matching_uids": [record.get("uid") for record in matches]}


def csv_rows(data):
    """Compatible with the existing benchmark; exact episode/airing checks stay in JSON.

    Title labels are deliberately omitted for generic episode codes and live:
    title-only matching cannot establish a channel, date or airing identity.
    """
    targets = {t["target_id"]: t for t in data["targets"]}
    for case in data["cases"]:
        target, expected = targets[case["target_id"]], case["expected"]
        title = display_title(target["snapshot_title"])
        notes = [f"V2 target={target['target_id']}; kind={target['kind']}; source={target['source']}",
                 "One known relevant target; no exhaustive relevance judgments or approved prose reference answer."]
        if target["kind"] == "live":
            notes.append(f"Dated EPG case: {target['record']['channel']}, {expected['filters']['live']} Europe/Berlin. "
                         "Judge channel/start/end/event identity from JSON and saved guide, not title alone. "
                         "Keep the matching guide frozen; a fresh guide may no longer contain this date.")
        yield {"id": case["id"], "question": case["query"], "language": case["language"],
               "response_language": case["language"], "category": case["category"], "conversation": "",
               "expected_tool": expected["tool"], "expected_query": "",
               "expected_filters": "; ".join(f"{key}={value}" for key, value in expected["filters"].items()),
               "expected_titles": f"{title}=3" if title and target["kind"] == "vod" else "",
               "expected_no_results": "", "expected_answer": "", "answer_must_contain": "",
               "human_label": "", "failure_category": "", "notes": " ".join(notes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT)
    parser.add_argument("--export-csv", action="store_true")
    parser.add_argument("--source-snapshot", type=Path, help="Read-only JSON copy of existing indexes and guides")
    args = parser.parse_args()
    data = json.loads(args.input.read_text())
    report = validate(data)
    if args.source_snapshot:
        snapshot = json.loads(args.source_snapshot.read_text())
        checked = {}
        for target in data["targets"]:
            source = target["source"]
            records = (snapshot["guides"][source.lower()]["records"] if target["kind"] == "live"
                       else snapshot["sources"][source]["movies"])
            checked[target["target_id"]] = resolve(target, records)
        report["catalogue_validation"] = checked
        if any(row["status"] != "verified" for row in checked.values()):
            raise SystemExit(json.dumps(report, ensure_ascii=False, indent=2))
    if args.export_csv:
        rows = list(csv_rows(data))
        with args.input.with_suffix(".csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
