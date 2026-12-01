"""UI payloads use the new audit without inventing user requirements."""
from eval.tracing import Trace
from ui.pipeline import result
from ui.demo import RUNS, with_explanation


def test_real_chat_response_checks_context_and_has_no_inferred_gold():
    record = {'uid': 'ARD:1', 'title': 'Example', 'source': 'ard', 'duration': 1800, 'subtitle_languages': []}
    trace = Trace('Find programmes with English subtitles')
    trace.step('Route query')
    trace.finish()
    state = {'query': trace.record['query'],
             'route': {'tool': 'search_db', 'filters': {'source': 'ard', 'subtitle_language': 'en', 'title': 'Example'}},
             'answer': 'Example [ARD:1]', 'entries': [{'movie': record}], 'report': {'cited': ['ARD:1']}}
    payload = result(state, trace.record)
    audit = payload['metrics']['filter_audit']
    assert audit['scope'] == 'llm_context'
    assert audit['expected']['status'] == 'not_evaluated'
    assert audit['applied']['counts'] == {'match': 0, 'violation': 0, 'unknown': 1}
    assert 'title' not in audit['applied']['filters']
    assert 'rows' not in audit['applied']
    assert payload['metrics']['cited_filter_audit']['scope'] == 'cited_programmes'
    assert payload['metrics']['cited_filter_audit']['applied']['returned'] == 1


def test_labelled_demo_exposes_the_dropped_requirement():
    run = next(run for run in RUNS if run['question'].startswith('Demo fixture:'))
    audit = with_explanation(run)['metrics']['filter_audit']
    assert audit['scope'] == 'cited_programmes_replay'
    assert audit['applied']['verified_share'] == 1
    assert audit['expected']['counts'] == {'match': 1, 'violation': 1, 'unknown': 1}
    assert audit['filter_changes']['missing'] == {'subtitle_language': 'en'}


def test_old_recordings_do_not_claim_to_know_expected_requirements():
    run = next(run for run in RUNS if 'evaluation_expected_filters' not in run
               and any(isinstance(s['data'].get('route'), dict) and s['data']['route'].get('tool') == 'search_db' for s in run['steps']))
    audit = with_explanation(run)['metrics']['filter_audit']
    assert audit['expected']['status'] == 'not_evaluated'


def test_browser_renderer_handles_absent_gold_unknown_counts_and_html():
    import json
    from pathlib import Path
    import shutil
    import subprocess
    import pytest

    node = shutil.which('node')
    if not node:
        pytest.skip('Node is needed for this optional browser renderer check')
    code = (Path(__file__).parents[1] / 'ui/static/app.js').read_text()
    renderer = code[code.index('function filterAuditHtml('):code.index('window.filterAuditHtml =')]
    payload = {'scope': '<img src=x>', 'applied': {'status': 'evaluated', 'verified_share': 1,
               'counts': {'match': 1, 'violation': 0, 'unknown': 1}}, 'expected': {'status': 'not_evaluated'}}
    script = "const assert=require('node:assert/strict'); const esc=s=>String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])); const number=String;const window={uiText:{locale:()=>'en'}};const tr=(s,...v)=>s.replace(/\\{(\\d+)\\}/g,(_,i)=>v[i]);\n" + renderer
    script += '\nconst html=filterAuditHtml(' + json.dumps(payload) + ');'
    script += "assert(html.includes('Not evaluated'));assert(html.includes('1 unknown'));assert(html.includes('&lt;img'));assert(!html.includes('<img'));"
    subprocess.run([node, '-e', script], check=True, capture_output=True, text=True)


def test_completed_job_preserves_the_same_audit_in_execution_history(monkeypatch, tmp_path):
    import threading
    from types import SimpleNamespace
    from eval import executions
    from ui.pipeline import Jobs

    monkeypatch.setattr(executions, 'DATABASE', tmp_path / 'history.sqlite3')
    def invoke(inputs):
        inputs['trace'].step('Show summary')
        return {'route': {'tool': 'search_db', 'filters': {'subtitle_language': 'en'}},
                'entries': [{'movie': {'uid': 'ARD:1', 'subtitle_languages': []}}]}
    jobs = Jobs.__new__(Jobs)
    jobs.models = {}
    jobs.graph = SimpleNamespace(invoke=invoke)
    jobs.busy = threading.Lock()
    jobs.busy.acquire()
    jobs.jobs = {'audit': {'trace': Trace('English subtitles'), 'history': [], 'history_summary': '', 'error': None}}
    jobs.run('audit')
    stored = executions.load_execution('audit')
    assert stored['filter_audit']['applied']['counts']['unknown'] == 1
    assert stored['filter_audit']['expected']['status'] == 'not_evaluated'
    assert stored['filter_audit'] == jobs.get('audit')['result']['metrics']['filter_audit']
    assert stored['cited_filter_audit']['applied']['returned'] == 0


def test_context_and_visible_cards_have_independent_audit_denominators():
    from ui.pipeline import context_filter_audit, cited_filter_audit
    state = {'route': {'tool': 'search_db', 'filters': {'subtitle_language': 'en'}},
             'entries': [{'movie': {'uid': 'ARD:known', 'subtitle_languages': ['en']}},
                         {'movie': {'uid': 'ARD:unknown', 'subtitle_languages': []}}],
             'report': {'cited': ['ARD:unknown']}}
    assert context_filter_audit(state)['applied']['counts'] == {'match': 1, 'violation': 0, 'unknown': 1}
    assert cited_filter_audit(state)['applied']['counts'] == {'match': 0, 'violation': 0, 'unknown': 1}
