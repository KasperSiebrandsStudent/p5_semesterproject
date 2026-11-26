"""Offline checks for the generated benchmark's date and conversation handling."""

import hashlib
from collections import Counter
import shutil
import subprocess
import sys
from datetime import datetime, timezone

from eval.benchmark import cases, daily_cases
from config import ROOT
from eval.catalogue_metrics import dataset_v3


def test_generator_is_deterministic_and_has_conversations(tmp_path):
    path = ROOT / daily_cases.TEMPLATE
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    generated = tmp_path / "generated.csv"
    dataset_v3.main(generated)
    assert hashlib.sha256(generated.read_bytes()).hexdigest() == before
    rows = cases.read_cases(path)
    assert len(rows) == 200
    assert Counter(row['category'] for row in rows)['title_lookup'] == 50
    missing = [row for row in rows if row['category'] == 'no_results']
    assert len(missing) == 10 and all(row['expected_no_results'] for row in missing)
    assert Counter(row['language'] for row in missing) == {'da': 5, 'en': 5}
    chats = [chat for chat in cases.conversations(rows) if len(chat) > 1]
    assert len(chats) == 10
    assert all([turn["expected_tool"] for turn in chat] == ["search_db", "llm_answer"] for chat in chats)


def test_live_date_tracks_guide_timezone_without_changing_template():
    rows = cases.read_cases(ROOT / daily_cases.TEMPLATE)
    dated = daily_cases.for_day(rows, datetime(2026, 11, 25, 23, 30, tzinfo=timezone.utc))
    live = [row for row in dated if row["category"] == "live"]
    assert len(live) == 58
    assert all(row["expected_filters"]["live"].startswith("2026-11-26T") for row in live)
    assert all("26. november 2026" in row["question"] if row["language"] == "da"
               else "26 November 2026" in row["question"] for row in live)
    assert next(row for row in rows if row["category"] == "live")["expected_filters"]["live"].startswith("2026-11-25T")


def test_live_match_uses_nearest_verified_airing_for_both_languages():
    from eval.benchmark import validation
    rows = cases.read_cases(ROOT / daily_cases.TEMPLATE)
    pair = [row for row in rows if row['id'] in ('catalogue-source-47-da', 'catalogue-source-47-en')]
    dated = daily_cases.for_day(pair, datetime(2026, 11, 26, 7, 32, tzinfo=timezone.utc))
    guides = {'zdf': [
        {'id': 'earlier', 'source': 'zdf', 'channel': 'zdf_neo', 'title': 'Bares für Rares',
         'start_time': '2026-11-26T18:20:00Z', 'end_time': '2026-11-26T19:15:00Z',
         'subtitle_languages': ['de']},
        {'id': 'current', 'source': 'zdf', 'channel': 'zdf_neo', 'title': 'The Rookie',
         'start_time': '2026-11-26T19:15:00Z', 'end_time': '2026-11-26T19:55:00Z',
         'subtitle_languages': []},
    ]}
    matched = daily_cases.match_live_questions(dated, guides)
    assert all(row['expected_filters']['live'] == '2026-11-26T20:14' for row in matched)
    assert all('20:14' in row['question'] and '20:30' not in row['question'] for row in matched)
    assert not validation.live_evidence(matched, guides)['missing_positive_cases']
    assert all(row['expected_filters']['live'] == '2026-11-26T20:30' for row in dated)


def test_live_match_keeps_question_when_no_verified_airing_exists():
    rows = cases.read_cases(ROOT / daily_cases.TEMPLATE)
    case = next(row for row in rows if row['id'] == 'catalogue-source-47-en')
    dated = daily_cases.for_day([case], datetime(2026, 11, 26, tzinfo=timezone.utc))
    assert daily_cases.match_live_questions(dated, {'zdf': []}) == dated


def test_custom_missing_file_is_not_replaced(tmp_path):
    path = tmp_path / "custom.csv"
    assert daily_cases.ensure_template(path) == path
    assert not path.exists()


def test_generator_runs_standalone_with_only_its_own_source(tmp_path):
    script_dir = tmp_path / "eval" / "catalogue_metrics"
    cases_dir = tmp_path / "eval" / "cases"
    script_dir.mkdir(parents=True)
    cases_dir.mkdir(parents=True)
    script = script_dir / "dataset_v3.py"
    shutil.copy(dataset_v3.__file__, script)
    shutil.copy(dataset_v3.SOURCE_FILE, cases_dir / dataset_v3.SOURCE_FILE.name)
    subprocess.run([sys.executable, str(script)], cwd=tmp_path, check=True)
    assert (cases_dir / dataset_v3.OUTPUT_FILE.name).read_bytes() == dataset_v3.OUTPUT_FILE.read_bytes()
