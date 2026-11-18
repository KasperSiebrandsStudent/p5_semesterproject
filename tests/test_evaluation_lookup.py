import json
import threading

from eval.citations import citations
from eval.filters import filter_metrics, compare_filters
from eval.lookup import check_facts
from eval.semantics import score_answer
from eval.tracing import Trace
from retrieval.bm25 import verify, show_summary


MOVIE = {'uid': 'ARD:18', 'source_id': 'native-abc', 'source': 'ard', 'title': 'Example',
         'description': 'Wild animals.', 'duration': 3600, 'audio_languages': ['de'], 'file': 'database'}
ENTRIES = [{'movie': MOVIE}]


class Encoder:
    def encode(self, texts):
        self.texts = texts
        return [[1, 0] for _ in texts]


def test_citation_after_period_keeps_claim_and_strips_id_from_embedding():
    encoder = Encoder()
    scores = score_answer('Example lasts 90 minutes. [ARD:18]', ENTRIES, encoder)
    assert '90 minutes' in scores[0]['claim']
    assert '90 minutes' in encoder.texts[0] and '[ARD:18]' not in encoder.texts[0]
    assert 'duration: 3600' in encoder.texts[1]


def test_native_and_unknown_citations_use_the_same_lookup():
    uid = '3cat:crid://asset/123'
    entries = [{'movie': dict(MOVIE, uid=uid)}]
    assert citations(f'Example [{uid}] [{uid}]') == [uid]
    assert verify(f'Example [{uid}]', entries, Trace('q'))['cited'] == [uid]
    report = verify('Invented [ARD:invented]', ENTRIES, Trace('q'))
    assert report['invalid'] == ['ARD:invented']
    assert report['citation_status'] == 'invalid'


def test_missing_citations_do_not_print_ok(capsys):
    trace = Trace('q')
    report = verify('It lasts 90 minutes.', ENTRIES, trace)
    assert report['citation_status'] == 'missing'
    assert report['fact_status'] == 'not_checked'
    show_summary(report, [], ENTRIES, trace)
    assert 'citations OK' not in capsys.readouterr().out


def test_structured_lookup_checks_value_and_unknown():
    rows = check_facts([{'uid': 'ARD:18', 'field': 'duration', 'value': 3600},
                        {'uid': 'ARD:18', 'field': 'duration', 'value': 5400},
                        {'uid': 'ARD:18', 'field': 'subtitle_languages', 'value': 'en'},
                        {'uid': 'ARD:999', 'field': 'duration', 'value': 3600}], ENTRIES)
    assert [r['verdict'] for r in rows] == ['supported', 'contradicted', 'unknown', 'unknown']
    assert rows[0]['source_id'] == 'native-abc'


def test_filters_separate_unknown_violations_and_recall():
    rows = [dict(MOVIE, id='a'), dict(MOVIE, id='b', audio_languages=['en']),
            dict(MOVIE, id='c', audio_languages=[])]
    for row in rows:
        row.pop('source_id')
    result = filter_metrics(rows, {'audio_language': 'de'}, ['a', 'd'])
    assert (result['match'], result['violation'], result['unknown']) == (1, 1, 1)
    assert result['recall'] == .5 and result['missing_ids'] == ['d']
    assert filter_metrics([], {}, [])['compliance'] is None
    assert compare_filters({'audio_language': 'de'}, {})['missing_or_changed'] == {'audio_language': 'de'}


def test_trace_saves_unique_files_with_evidence(tmp_path, monkeypatch):
    from eval import tracing
    monkeypatch.setattr(tracing, 'TRACE_DIR', tmp_path / 'nested')
    traces = [Trace('q'), Trace('q')]
    paths = []
    for trace in traces:
        trace.step('lookup')
        trace.add(evidence=MOVIE, fact_status='not_checked')
        trace.finish()
        paths.append(trace.save())
    assert paths[0] != paths[1]
    assert json.loads(paths[0].read_text())['steps'][0]['data']['evidence']['source_id'] == 'native-abc'


def test_ui_saves_a_trace_and_releases_lock(tmp_path, monkeypatch):
    from eval import tracing
    from ui.pipeline import Jobs, steps
    monkeypatch.setattr(tracing, 'TRACE_DIR', tmp_path)
    class Graph:
        def invoke(self, state):
            state['trace'].step('Check citations')
            state['trace'].add(citation_status='valid', fact_status='not_checked', evidence=[MOVIE])
            return {'answer': 'Example [ARD:18]'}
    jobs = Jobs.__new__(Jobs)
    jobs.graph = Graph()
    jobs.busy = threading.Lock()
    jobs.busy.acquire()
    jobs.jobs = {'job': {'trace': Trace('q'), 'state': None, 'error': None, 'started': 0}}
    jobs.run('job')
    assert not jobs.busy.locked()
    assert len(list(tmp_path.glob('*.json'))) == 1
    assert steps(jobs.jobs['job']['trace'].record)[0]['data']['evidence'] == [MOVIE]


def test_citation_alone_is_not_a_semantic_claim():
    assert score_answer('[ARD:18]', ENTRIES, Encoder()) == []


def test_trace_save_failure_releases_ui_lock(tmp_path, monkeypatch):
    from ui.pipeline import Jobs
    class Graph:
        def invoke(self, state):
            return {'answer': 'hello'}
    def fail(*args, **kwargs):
        raise OSError('test disk failure')
    monkeypatch.setattr(Trace, 'save', fail)
    jobs = Jobs.__new__(Jobs)
    jobs.graph = Graph()
    jobs.busy = threading.Lock()
    jobs.busy.acquire()
    jobs.jobs = {'job': {'trace': Trace('q'), 'state': None, 'error': None, 'started': 0}}
    jobs.run('job')
    assert not jobs.busy.locked()
    assert jobs.jobs['job']['error']


def test_exact_source_record_is_preserved_on_database_load(monkeypatch):
    from types import SimpleNamespace
    from eval import sources
    from data.psm import database
    point = SimpleNamespace(id=18, payload=dict(MOVIE, id='native-abc', uid='ard:native-abc'))
    monkeypatch.setattr(database, 'connect', lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(database, 'read', lambda client, source: [point])
    loaded = sources.load_from_database('ARD')[0]
    assert loaded['uid'] == 'ARD:18'
    assert loaded['source_id'] == 'native-abc'
    assert loaded['source_uid'] == 'ard:native-abc'


def test_semantic_trace_records_evidence_identity_and_hash(monkeypatch):
    from retrieval import bm25
    monkeypatch.setattr(bm25, 'score_answer', lambda answer, entries: [])
    trace = Trace('q')
    bm25.semantic_faithfulness('Example [ARD:18]', ENTRIES, trace)
    data = trace.record['steps'][-1]['data']
    assert data['evidence'][0]['source_id'] == 'native-abc'
    assert len(data['evidence_sha256']) == 64
    assert data['fact_status'] == 'not_checked'
