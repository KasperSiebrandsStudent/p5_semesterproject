from eval.citations import cited_text
from eval.lookup import check_facts
from eval.semantics import score_answer


ENTRIES = [
    {'movie': {'uid': 'ARD:18', 'source_id': 'ard-native', 'title': 'River', 'duration': 3600,
               'audio_languages': ['de', 'en'], 'subtitle_languages': ['de'], 'description': 'A river documentary.'}},
    {'movie': {'uid': '3CAT:19', 'source_id': 'cat-native', 'title': 'Mountains', 'duration': 5400,
               'audio_languages': ['ca'], 'subtitle_languages': [], 'description': 'A mountain documentary.'}},
]


class Encoder:
    def encode(self, texts):
        self.texts = texts
        return [[1, 0] for _ in texts]


def test_language_lists_are_not_contradicted_by_order():
    result = check_facts([{'uid': 'ARD:18', 'field': 'audio_languages', 'value': ['en', 'de']}], ENTRIES)
    assert result[0]['verdict'] == 'supported'


def test_language_presence_wrong_language_and_missing_metadata_are_distinct():
    result = check_facts([
        {'uid': 'ARD:18', 'field': 'audio_languages', 'value': 'en'},
        {'uid': 'ARD:18', 'field': 'audio_languages', 'value': 'ca'},
        {'uid': '3CAT:19', 'field': 'subtitle_languages', 'value': 'en'},
        {'uid': 'unknown:1', 'field': 'audio_languages', 'value': 'en'},
    ], ENTRIES)
    assert [r['verdict'] for r in result] == ['supported', 'contradicted', 'unknown', 'unknown']


def test_duration_from_another_programme_is_not_valid_evidence():
    result = check_facts([{'uid': 'ARD:18', 'field': 'duration', 'value': 5400}], ENTRIES)
    assert result[0]['verdict'] == 'contradicted'
    assert result[0]['source_id'] == 'ard-native'


def test_conflicting_records_with_same_uid_are_not_silently_chosen():
    result = check_facts([{'uid': 'ARD:18', 'field': 'duration', 'value': 5400}],
                         [ENTRIES[0], {'movie': dict(ENTRIES[0]['movie'], duration=5400, source_id='different-native')}])
    assert result[0]['verdict'] == 'unknown'
    assert result[0]['reason'] == 'ambiguous_id'


def test_two_programmes_in_separate_lines_keep_their_own_claim():
    answer = '**River** lasts 60 minutes. [ARD:18]\n**Mountains** lasts 90 minutes. [3CAT:19]'
    scores = score_answer(answer, ENTRIES, Encoder())
    assert len(scores) == 2
    assert '60 minutes' in scores[0]['claim'] and 'Mountains' not in scores[0]['claim']
    assert '90 minutes' in scores[1]['claim'] and 'River' not in scores[1]['claim']


def test_adjacent_citations_after_a_period_share_the_preceding_sentence():
    answer = 'Both programmes are documentaries. [ARD:18] [3CAT:19]'
    assert 'documentaries' in cited_text(answer, 'ARD:18')
    assert 'documentaries' in cited_text(answer, '3CAT:19')


def test_leading_citation_on_a_new_line_does_not_attach_to_previous_programme():
    answer = 'River lasts 60 minutes.\n[3CAT:19] Mountains lasts 90 minutes.'
    claim = cited_text(answer, '3CAT:19')
    assert 'Mountains' in claim and 'River' not in claim
    assert '60 minutes' not in claim


def test_citation_only_line_does_not_claim_the_preceding_paragraph():
    answer = 'River lasts 60 minutes.\n\n[ARD:18]'
    assert score_answer(answer, ENTRIES, Encoder()) == []


def test_citation_after_quoted_sentence_keeps_the_actual_statement():
    answer = '"River lasts 60 minutes." [ARD:18]'
    assert '60 minutes' in cited_text(answer, 'ARD:18')


def test_touching_citations_after_period_are_both_bound():
    answer = 'Both are documentaries. [ARD:18][3CAT:19]'
    assert 'documentaries' in cited_text(answer, '3CAT:19')


def test_shared_sentence_is_flagged_for_review_not_declared_verified():
    from eval.citations import binding_report
    report = binding_report('Both are documentaries. [ARD:18] [3CAT:19]')
    assert report['needs_review']
    assert len(report['shared_citation_segments']) == 1
    assert report['shared_citation_segments'][0]['citations'] == ['ARD:18', '3CAT:19']


def test_uncited_sentence_is_visible_without_extending_final_citation():
    from eval.citations import binding_report
    answer = 'River is about animals. It lasts 60 minutes [ARD:18].'
    report = binding_report(answer)
    assert report['uncited_segments'] == ['River is about animals.']
    assert report['needs_review']
    assert 'animals' not in cited_text(answer, 'ARD:18')


def test_identical_duplicate_records_keep_the_same_evidence():
    claim = {'uid': 'ARD:18', 'field': 'duration', 'value': 3600}
    result = check_facts([claim], [ENTRIES[0], ENTRIES[0]])
    assert result[0]['verdict'] == 'supported'


def test_frozen_metadata_cases_cover_known_wrong_unknown_and_swapped_ids():
    import json
    from config import ROOT
    from eval.fact_checks import run_suite
    suite = json.loads((ROOT / 'eval/cases/metadata_facts_v1.json').read_text())
    report = run_suite(suite)
    assert report['summary'] == {'cases': 21, 'passed': 21, 'supported': 6, 'contradicted': 10, 'unknown': 5}
    assert report['trace']['timing'] is not None
    assert report['trace']['evidence'] == suite['fixtures']


def test_saved_trace_contains_route_answer_sources_and_binding(tmp_path, monkeypatch):
    import json
    import threading
    import time
    from config import ROOT
    from eval import tracing, semantics
    from orchestrator import graph as graph_module, nodes
    from ui.pipeline import Jobs
    suite = json.loads((ROOT / 'eval/cases/metadata_facts_v1.json').read_text())
    records = [dict(record, file='frozen snapshot') for record in suite['fixtures'][:2]]
    answer = '\n'.join(f"{r['title']} lasts {r['duration']} seconds. [{r['uid']}]" for r in records)
    class Retriever:
        def search_rankings(self, filled, limit_per_source, source_constraints, mode):
            return {r['source'].upper(): {method: [(1.0, r)] for method in ('bm25', 'dense', 'rrf')} for r in records}
    class Router:
        def route(self, query, trace):
            trace.step('Route query')
            return {'tool': 'search_db', 'query': None, 'filters': {}}
        def build_filled(self, keywords, filters):
            return []
        def decide(self, results):
            return results
    def write_answer(query, context, trace, feedback):
        assert all(r['title'] in context for r in records)
        trace.step('Write answer')
        trace.add(answer=answer)
        return answer
    monkeypatch.setattr(tracing, 'TRACE_DIR', tmp_path)
    monkeypatch.setattr(graph_module, 'PRINT_SEARCH', False)
    monkeypatch.setattr(nodes, 'PRINT_SEARCH', False)
    monkeypatch.setattr(nodes, 'write_answer', write_answer)
    monkeypatch.setattr(semantics, 'OllamaEncoder', lambda model: Encoder())
    jobs = Jobs.__new__(Jobs)
    jobs.graph = graph_module.build_graph(Retriever(), Router())
    jobs.evaluation_runs = {}
    jobs.evaluation_lock = threading.Lock()
    jobs.busy = threading.Lock()
    jobs.busy.acquire()
    jobs.jobs = {'controlled': {'trace': tracing.Trace('Compare the duration of the two programmes.'),
                               'state': None, 'error': None, 'started': time.time()}}
    jobs.run('controlled')
    state = jobs.get('controlled')
    assert state['status'] == 'complete'
    assert len(state['result']['programmes']) == 2
    assert state['evaluation']['rankings']['rrf']
    path = next(tmp_path.glob('trace_*.json'))
    saved = json.loads(path.read_text())
    assert saved['trace_id'] == state['trace_id']
    data = {step['title']: step['data'] for step in saved['steps']}
    assert data['Route query']['route']['tool'] == 'search_db'
    assert data['Write answer']['answer'] == answer
    assert data['Check citations']['citation_binding']['needs_review'] is False
    assert {r['source_id'] for r in data['Semantic faithfulness']['evidence']} == {r['source_id'] for r in records}
    assert data['Semantic faithfulness']['fact_status'] == 'not_checked'
    assert len(data['Show summary']['sources']) == 2
    assert state['steps'][next(i for i,s in enumerate(state['steps']) if s['label']=='Check citations')]['data']['citation_binding']
