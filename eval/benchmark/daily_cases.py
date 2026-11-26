"""Prepare dated live questions without modifying the versioned question template."""

from copy import deepcopy
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from config import load_yaml, project_path

TEMPLATE = "eval/cases/catalogue_bilingual_200_v3.csv"
MONTHS_DA = ("januar", "februar", "marts", "april", "maj", "juni", "juli", "august", "september", "oktober", "november", "december")
MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def ensure_template(path):
    """Generate the standard template if missing; never replace custom files."""
    path = project_path(path)
    if not path.is_file() and path == project_path(TEMPLATE):
        from eval.catalogue_metrics.dataset_v3 import main
        main()
    return path


def for_day(cases, when):
    """Date live questions in the guide timezone, retaining their requested time."""
    timezone = ZoneInfo(load_yaml("psm.yaml").get("epg_timezone", "Europe/Berlin"))
    day = when.astimezone(timezone).date()
    result = deepcopy(cases)
    for case in result:
        if case.get("category") != "live":
            continue
        filters = case.get("expected_filters") or {}
        stamp = filters.get("live")
        if not stamp:
            raise ValueError(f"Live case {case['id']} has no expected time")
        old_day = datetime.fromisoformat(stamp).date()
        if case.get("language") == "da":
            old_text = f"{old_day.day}. {MONTHS_DA[old_day.month - 1]} {old_day.year}"
            new_text = f"{day.day}. {MONTHS_DA[day.month - 1]} {day.year}"
        elif case.get("language") == "en":
            old_text = f"{old_day.day} {MONTHS_EN[old_day.month - 1]} {old_day.year}"
            new_text = f"{day.day} {MONTHS_EN[day.month - 1]} {day.year}"
        else:
            raise ValueError(f"Unsupported language in live case {case['id']}")
        if old_text not in case["question"]:
            raise ValueError(f"Live date not found in case {case['id']}")
        case["question"] = case["question"].replace(old_text, new_text)
        filters["live"] = day.isoformat() + stamp[10:]
        case["notes"] = "Live question dated at run start; inspect the saved guide snapshot for event evidence."
    return result


def match_live_questions(cases, guides):
    """Use the nearest verified airing on the same day for each live question."""
    from eval.benchmark.validation import live_evidence

    timezone = ZoneInfo(load_yaml("psm.yaml").get("epg_timezone", "Europe/Berlin"))
    result = deepcopy(cases)
    for case in result:
        if case.get("category") != "live" or case.get("expected_no_results"):
            continue
        filters = case["expected_filters"]
        requested = datetime.fromisoformat(filters["live"]).replace(tzinfo=timezone)
        source = str(filters.get("source", ""))
        records = next((value for key, value in guides.items() if key.casefold() == source.casefold()), [])
        candidates = []
        day_start = datetime.combine(requested.date(), time.min, timezone)
        day_end = day_start + timedelta(days=1)
        for record in records:
            if str(record.get("channel", "")).casefold() != str(filters.get("channel", "")).casefold():
                continue
            try:
                start = datetime.fromisoformat(str(record["start_time"]).replace("Z", "+00:00"))
                end = datetime.fromisoformat(str(record["end_time"]).replace("Z", "+00:00"))
                start = start.replace(tzinfo=timezone) if start.tzinfo is None else start.astimezone(timezone)
                end = end.replace(tzinfo=timezone) if end.tzinfo is None else end.astimezone(timezone)
            except (KeyError, ValueError, TypeError):
                continue
            first = max(start, day_start)
            first = first.replace(second=0, microsecond=0) + (timedelta(minutes=1) if first.second or first.microsecond else timedelta())
            last = (min(end, day_end) - timedelta(microseconds=1)).replace(second=0, microsecond=0)
            if first > last:
                continue
            candidate_time = min(max(requested, first), last).replace(second=0, microsecond=0)
            candidate = deepcopy(case)
            candidate["expected_filters"]["live"] = candidate_time.strftime("%Y-%m-%dT%H:%M")
            if not live_evidence([candidate], {source: [record]})["missing_positive_cases"]:
                candidates.append(candidate_time)
        if not candidates:
            continue
        selected = min(candidates, key=lambda value: (abs((value - requested).total_seconds()), value))
        old_time, new_time = requested.strftime("%H:%M"), selected.strftime("%H:%M")
        if old_time not in case["question"]:
            raise ValueError(f"Live time not found in case {case['id']}")
        case["question"] = case["question"].replace(old_time, new_time, 1)
        filters["live"] = selected.strftime("%Y-%m-%dT%H:%M")
        if selected != requested:
            case["notes"] += f" Time changed from {old_time} to {new_time} to match the frozen guide."
    return result
