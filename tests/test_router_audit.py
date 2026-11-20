"""Router gold and diagnostics: no model server or catalogue required."""

import json
from pathlib import Path

import pytest

from config import ROOT
from eval.router_audit import assess, call_errors, rows_from_cases, summarize
from finetune.router_audit import run_question
from models.decision import DecisionModel
from models.query_builder import load_template

CASES = ROOT / 'eval/cases/functiongemma_bilingual_v1.json'


def router(raw):
    model = DecisionModel.__new__(DecisionModel)
    model.finetuned = True
    model.template = load_template()
    calls = []
    def generate(question):
        calls.append(question)
        return raw
    model._generate = generate
    return model, calls


def test_pairs_have_schema_valid_independent_gold_and_no_age_or_geo():
    data = json.loads(CASES.read_text())
    rows = rows_from_cases(data)
    assert len(rows) == 50
    assert len({row['pair_id'] for row in rows}) == 25
    assert len({row['question'] for row in rows}) == 50
    assert all(not {'age_rating', 'territory'} & row['call']['arguments'].keys() for row in rows)
    assert any(row['regression'] for row in rows)
    broken = json.loads(CASES.read_text())
    broken['pairs'][0]['questions'].pop('en')
    with pytest.raises(ValueError):
        rows_from_cases(broken)


def test_dropped_subtitle_cannot_get_perfect_requirements_score():
    expected = {'name': 'search_db', 'arguments': {'source': 'ard', 'subtitle_language': 'en'}}
    got = {'name': 'search_db', 'arguments': {'source': 'ard', 'audio_language': 'en'}}
    result = assess(expected, got)
    assert result['scores']['tool'] and not result['scores']['requirements_exact']
    assert result['fields']['missing'] == {'subtitle_language': 'en'}
    assert result['fields']['extra'] == {'audio_language': 'en'}


def test_wrong_tool_is_not_hidden_by_high_argument_f1():
    expected = {'name': 'search_db', 'arguments': {'source': 'ard'}}
    got = {'name': 'llm_answer', 'arguments': {'source': 'ard'}}
    result = assess(expected, got)
    assert result['scores']['f1'] == 1  # legacy definition is deliberately preserved
    assert not result['scores']['valid'] and not result['scores']['requirements_exact']


@pytest.mark.parametrize('value', ['nan', 'inf', '30.5', 0, 601, True])
def test_invalid_duration_is_not_a_valid_schema_value(value):
    assert call_errors({'name': 'search_db', 'arguments': {'max_duration_minutes': value}})


def test_text_differences_need_review_not_false_semantic_exact_match():
    expected = {'name': 'search_db', 'arguments': {'query': 'wild animals', 'source': 'ard'}}
    got = {'name': 'search_db', 'arguments': {'query': 'wildlife', 'source': 'ARD'}}
    result = assess(expected, got)
    assert not result['scores']['exact']
    assert result['scores']['requirements_exact']
    assert not call_errors({'name': 'search_db', 'arguments': {'max_duration_minutes': '30'}})


def test_before_after_uses_one_generation_and_copies_parsed_arguments():
    row = rows_from_cases(json.loads(CASES.read_text()))[24]  # ARD/audio/duration
    model, calls = router('call:search_db{audio_language:de,max_duration_minutes:100}')
    result = run_question(model, row, 1)
    assert calls == [row['question']]
    assert 'source' not in result['parsed_route']['filters']
    assert result['final']['arguments']['source'] == 'ard'
    assert result['assessment']['raw']['fields']['missing'] == {'source': 'ard'}
    assert result['assessment']['final']['scores']['requirements_exact']


def test_consistently_wrong_bilingual_pair_is_not_counted_as_correct():
    rows = rows_from_cases(json.loads(CASES.read_text()))[26:28]
    model, _ = router('call:search_db{source:3cat,audio_language:en}')
    report = summarize([run_question(model, row, 1) for row in rows])
    assert report['pairs'][0]['raw']['requirements_agree']
    assert not report['pairs'][0]['raw']['both_requirements_correct']
    assert report['stages']['raw']['scores']['all']['n'] == 2


def test_failed_calls_stay_in_denominator_and_repeats_detect_instability():
    row = rows_from_cases(json.loads(CASES.read_text()))[24]
    model, _ = router('call:search_db{source:ard,audio_language:de,max_duration_minutes:100}')
    good = run_question(model, row, 1)
    def fail(question):
        raise TimeoutError('test timeout')
    model._generate = fail
    bad = run_question(model, row, 2)
    report = summarize([good, bad])
    assert report['errors'] == 1
    assert report['stages']['raw']['scores']['all']['requirements_exact'] == .5
    assert report['latency']['route']['n'] == 1
    assert report['stability'] == [{'id': row['id'], 'n': 2, 'raw': False, 'final': False}]


def test_rule_exception_keeps_raw_call_for_diagnosis(monkeypatch):
    row = rows_from_cases(json.loads(CASES.read_text()))[24]
    model, _ = router('call:search_db{source:ard,audio_language:de,max_duration_minutes:100}')
    def fail(*args, **kwargs):
        raise ValueError('rule failed')
    monkeypatch.setattr('models.decision.apply_scope', fail)
    result = run_question(model, row, 1)
    assert result['raw']['name'] == 'search_db'
    assert result['final'] is None and result['error']['type'] == 'ValueError'


def test_configured_channel_alias_is_not_a_false_requirement_error():
    expected = {'name': 'search_db', 'arguments': {'channel': 'Das Erste', 'live': 'tonight'}}
    got = {'name': 'search_db', 'arguments': {'channel': 'Daserste', 'live': 'tonight'}}
    result = assess(expected, got)
    assert not result['scores']['exact']
    assert result['scores']['requirements_exact']


def test_topic_coverage_stays_unknown_until_explicit_review():
    from eval.router_audit import apply_reviews
    row = rows_from_cases(json.loads(CASES.read_text()))[8]
    model, _ = router('call:search_db{query:wild animals}')
    record = run_question(model, row, 1)
    result = {'run_id': 'test-run', 'records': [record]}
    assert summarize([record])['intent_scores']['final']['accuracy'] is None
    reviews = {'run_id': 'test-run', 'reviewer': 'test reviewer', 'judgments': {
        row['id'] + '#1': {'raw': {'correct': False, 'reason': 'Documentary intent lost'},
                         'final': {'correct': False, 'reason': 'Documentary intent still lost'}}}}
    apply_reviews(result, reviews)
    assert result['audit']['intent_scores']['final'] == {
        'total': 1, 'assessed': 1, 'correct': 0, 'coverage': 1.0, 'accuracy': 0.0}
    with pytest.raises(ValueError):
        apply_reviews(result, dict(reviews, run_id='another-run'))


def test_unrequested_search_text_requires_review_even_with_correct_filters():
    row = rows_from_cases(json.loads(CASES.read_text()))[48]
    model, _ = router('call:search_db{releaseDate:2000,genres:2000}')
    record = run_question(model, row, 1)
    assert record['assessment']['raw']['scores']['requirements_exact']
    assert record['text_review']['required']
    assert summarize([record])['intent_scores']['raw']['accuracy'] is None


def test_router_loader_keeps_audit_evidence_and_reads_legacy_reports(monkeypatch, tmp_path):
    from eval import router_reports
    (tmp_path / 'eval_old.json').write_text(json.dumps({'model': 'old', 'scores': {'all': {'n': 1}}}))
    (tmp_path / 'eval_new.json').write_text(json.dumps({'model': 'new', 'run_id': 'audit-id',
        'scores': {'all': {'n': 2}}, 'audit': {'pairs': []}, 'manifest': {'git_commit': 'abc'},
        'records': [{'id': 'one'}]}))
    monkeypatch.setattr(router_reports, 'FOLDERS', (str(tmp_path),))
    reports = {row['model']: row for row in router_reports.router_reports()}
    assert reports['old']['audit'] is None and reports['old']['records'] == []
    assert reports['new']['records'] == [{'id': 'one'}]
    assert reports['new']['manifest']['git_commit'] == 'abc'


def test_audit_renderer_escapes_model_output_and_questions():
    import shutil
    import subprocess
    if not shutil.which('node'):
        pytest.skip('Node not installed')
    row = rows_from_cases(json.loads(CASES.read_text()))[0]
    model, _ = router('call:llm_answer{}')
    record = run_question(model, row, 1)
    record['question'] = '<img src=x onerror=alert(1)>'
    report = {'run_id': 'render', 'records': [record], 'audit': summarize([record])}
    js = (ROOT / 'ui/static/dashboard.js').read_text()
    renderer = js[js.index('function routerAuditHtml('):js.index('function renderRouterDetail(')]
    script = "const percent=v=>(100*v).toFixed(1)+'%'; const esc=v=>String(v??'').replace(/</g,'&lt;').replace(/>/g,'&gt;');\n" + renderer
    script += '\nprocess.stdout.write(routerAuditHtml(' + json.dumps(report) + '));'
    result = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    assert '<img' not in result.stdout and '&lt;img' in result.stdout
    assert 'Both correct against gold' in result.stdout
