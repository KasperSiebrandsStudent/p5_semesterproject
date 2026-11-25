"""Prepare dated live questions without modifying the versioned question template."""

from copy import deepcopy
from datetime import datetime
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
