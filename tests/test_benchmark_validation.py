"""Regression checks for fair routing, independent questions and dated gold."""
import copy

import pytest

from eval.benchmark import cases, daily_cases, setups, validation
from eval.benchmark.scores import score_route


@pytest.mark.parametrize(("live", "match"), [
    ("20:30", True),
    ("2026-11-26T19:30Z", True),
    ("tomorrow 20:30", False),
    ("2026-11-27T20:30", False),
    ("2026-11-26", False),
    ("26:30", False),
])
def test_live_filter_scores_the_search_window(monkeypatch, live, match):
    from datetime import datetime, timezone
    from data import clock

    monkeypatch.setattr(clock, "FROZEN", datetime(2026, 11, 26, 10, tzinfo=timezone.utc))
    case = {"expected_tool": "search_db", "expected_query": None,
            "expected_filters": {"source": "zdf", "live": "2026-11-26T20:30"}}
    observation = {"route": {"tool": "search_db", "filters": {"source": "zdf", "live": live}}}
    scores = score_route(case, observation)
    assert scores["filters_exact"] is match
    assert scores["filters_f1"] == (1.0 if match else 0.5)


def test_benchmark_has_no_exact_train_or_validation_overlap():
    rows = cases.read_cases(daily_cases.TEMPLATE)
    assert len(rows) == 200
    assert not any(validation.training_overlap(rows)['matches'].values())


def test_overlap_check_catches_a_known_training_question():
    result = validation.training_overlap([{'id': 'leak', 'question': 'Godmorgen!'}])
    assert 'leak' in result['matches']['current_generated_train']


def test_missing_titles_require_source_catalogue_and_no_title_match():
    from types import SimpleNamespace
    case = {'id': 'missing', 'category': 'no_results', 'expected_no_results': True,
            'expected_filters': {'source': 'ARD'}, 'question': 'Find "The Silent Lagoon" on ARD.'}
    search = SimpleNamespace(indexes={'ard': SimpleNamespace(movies=[{'title': 'Another Film'}])})
    assert validation.missing_title_evidence([case], search)['missing']['verified']
    search.indexes['ard'].movies.append({'uid': 'ard:1', 'title': 'The Silent Lagoon: Episode One'})
    evidence = validation.missing_title_evidence([case], search)['missing']
    assert not evidence['verified'] and evidence['matches'][0]['uid'] == 'ard:1'
    assert not validation.missing_title_evidence([case], SimpleNamespace(indexes={}))['missing']['verified']


def test_correct_title_search_is_not_an_extra_constraint():
    case = cases.read_cases(daily_cases.TEMPLATE)[0]
    observation = {'route': {'tool': 'search_db', 'filters': {'source': 'ard', 'title': 'Dream Scenario'}}}
    assert score_route(case, observation)['filters_exact']
    for key, value in [('cast', 'skuespiller'), ('audio_language', 'de'), ('max_duration_minutes', '40')]:
        bad = copy.deepcopy(observation)
        bad['route']['filters'][key] = value
        assert not score_route(case, bad)['filters_exact']
    observation['route']['filters'].pop('source')
    assert score_route(case, observation)['filters_missing'] == ['source=ard']


def test_strict_filter_scoring_remains_strict():
    case = cases.read_cases(daily_cases.TEMPLATE)[0]
    case['expected_filter_scope'] = 'all'
    assert not score_route(case, {'route': {'filters': {'source': 'ard', 'title': 'Dream Scenario'}}})['filters_exact']


def test_base_and_trained_share_prompt_parser_and_budget(monkeypatch):
    from models import decision
    from models.tool import FINETUNED_PROMPT
    parse = decision.DecisionModel._parse
    calls = []
    class Router:
        def __init__(self, **kwargs):
            self.model = kwargs['model']
            self.num_predict = kwargs['num_predict']
            calls.append(kwargs)
        def _generate(self, _):
            return {}
    monkeypatch.setattr(decision, 'DecisionModel', Router)
    routers = setups.Routers()
    trained, base = routers.get('functiongemma'), routers.get('functiongemma_base')
    assert trained.model != base.model
    assert trained.system_prompt == base.system_prompt == FINETUNED_PROMPT
    assert trained.finetuned is base.finetuned is True
    assert trained.num_predict == base.num_predict
    assert all(c['fallback'] is False for c in calls)
    raw = 'call:llm_answer{query:dogs}'
    assert parse(raw, finetuned=trained.finetuned) == parse(raw, finetuned=base.finetuned) == {'tool': 'llm_answer'}


def live_case():
    return {'id': 'live-en', 'category': 'live', 'expected_filters': {
        'source': 'ARD', 'channel': 'Das Erste', 'live': '2026-11-25T20:05',
        'subtitle_language': 'de', 'max_duration_minutes': '20'}, 'expected_titles': {}}


def airing():
    return {'uid': 'ard:event-1', 'source': 'ard', 'title': 'Tagesschau', 'channel': 'Das Erste',
            'start_time': '2026-11-25T19:00:00Z', 'end_time': '2026-11-25T19:15:00Z',
            'duration': 900, 'subtitle_languages': ['de']}


def test_live_gold_saves_identity_times_and_timezone():
    case, event = live_case(), airing()
    result = validation.live_evidence([case], {'ard': [event]})
    assert not result['missing_positive_cases']
    assert result['cases'][case['id']]['programmes'] == [event]
    assert result['cases'][case['id']]['timezone'] == 'Europe/Berlin'


@pytest.mark.parametrize('change', [
    {'subtitle_languages': []}, {'duration': 2400}, {'end_time': None},
    {'start_time': '2026-11-26T19:00:00Z', 'end_time': '2026-11-26T19:15:00Z'},
    {'channel': 'ONE'}, {'uid': None},
])
def test_invalid_or_unknown_live_metadata_is_not_positive_evidence(change):
    event = {**airing(), **change}
    assert validation.live_evidence([live_case()], {'ard': [event]})['missing_positive_cases'] == ['live-en']


def test_live_title_gold_cannot_silently_point_to_another_event():
    case = live_case()
    case['expected_titles'] = {'A different programme': 3}
    assert validation.live_evidence([case], {'ard': [airing()]})['missing_positive_cases']


def test_missing_live_gold_is_recorded_and_suite_continues(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import json
    from eval.benchmark import suite, __main__ as cli
    from tests.test_grading import FakeSearch, fake_run_all

    @contextmanager
    def frozen(search, name, guide_snapshot=None):
        guide_snapshot.parent.mkdir(parents=True, exist_ok=True)
        guide_snapshot.write_text('{"guides": {}}')
        yield {'frozen_at': '2026-11-25T12:00:00+00:00'}

    monkeypatch.setattr(suite, 'frozen', frozen)
    monkeypatch.setattr(cli, 'load_pipeline', lambda: FakeSearch())
    monkeypatch.setattr(cli, 'run_all', fake_run_all)
    monkeypatch.setattr(validation, 'training_overlap', lambda rows: {'matches': {}})
    monkeypatch.setitem(suite.SETTINGS['benchmark'], 'bootstrap_samples', 5)

    path = suite.run_suite('v001_missinggold', selected=['pl1'], folder=tmp_path)
    results = json.loads(path.read_text())
    assert len(results['runs']) == 200
    progress = json.loads((tmp_path / 'v001_missinggold' / 'progress.json').read_text())
    assert progress['status'] == 'done'
    assert progress['done_runs'] == progress['total_runs'] == 200
    evidence = json.loads((tmp_path / 'v001_missinggold' / 'raw' / 'live_evidence.json').read_text())
    assert len(evidence['missing_positive_cases']) == 58
    assert {'catalogue-source-47-da', 'catalogue-source-47-en'} <= set(evidence['missing_positive_cases'])
    saved_cases = json.loads((tmp_path / 'v001_missinggold' / 'raw' / 'cases.json').read_text())
    assert all('No matching airing was verified' in case['notes']
               for case in saved_cases if case['category'] == 'live')
    negatives = [case for case in saved_cases if case['category'] == 'no_results']
    assert len(negatives) == 10 and all(case['expected_no_results'] is None for case in negatives)
    title_evidence = json.loads((tmp_path / 'v001_missinggold' / 'raw' / 'missing_title_evidence.json').read_text())
    assert all(not item['verified'] for item in title_evidence.values())


def test_container_revision_is_recorded_without_git(monkeypatch):
    from eval.benchmark import report
    def missing(*a, **kw):
        raise FileNotFoundError('git')
    monkeypatch.setattr(report.subprocess, 'run', missing)
    monkeypatch.setenv('EBU_GIT_COMMIT', 'a' * 40)
    assert report.git_commit() == 'a' * 40
    monkeypatch.setenv('EBU_GIT_COMMIT', 'not-a-revision')
    assert report.git_commit() is None


def test_empty_model_answer_is_an_observed_failure(monkeypatch):
    from eval.benchmark.run import observe
    from orchestrator.graph import build_graph
    class Router:
        def route(self, query, trace):
            trace.step('Route query')
            return {'tool': 'llm_answer'}
    monkeypatch.setattr('orchestrator.nodes.generate_llm_answer', lambda **kwargs: '')
    result, _ = observe(build_graph(None, Router()), 'Explain what an episode number means.', [], 'en')
    assert result['answer'] == ''
    assert 'empty answer' in result['error']


def test_existing_psm_catalogue_does_not_download_legacy_kaggle(monkeypatch):
    from eval.benchmark import __main__ as cli
    from retrieval import bm25
    from models import llm
    from data import downloader
    def blocked(*a, **kw):
        raise AssertionError('Benchmark must not download unrelated Kaggle data')
    monkeypatch.setattr(downloader, 'download_and_prepare', blocked)
    monkeypatch.setattr(llm, 'start_llm', lambda: None)
    search = object()
    monkeypatch.setattr(bm25, 'BM25Search', lambda: search)
    assert cli.load_pipeline() is search
