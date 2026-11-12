import copy
import json
from unittest.mock import patch

import pytest
from webui.translation import translate_programmes
from webui.server import Jobs


ROWS = [{'uid':'ard:1','title':'Originaltitel','description':'Originalbeschreibung'},
        {'uid':'3cat:2','title':'T1xC12 - De pel·lícula','description':None}]


def translated(payload):
    return {'translations':[{**r,'title':'Translated '+r['title'],
        'description':('Translated '+r['description']) if r['description'] else r['description']}
        for r in payload['programmes']]}


def test_translation_preserves_sources_input_and_missing_fields():
    original = copy.deepcopy(ROWS)
    calls = []
    def generate(payload):
        calls.append(payload)
        return translated(payload)
    values = translate_programmes('  Find noget på dansk.  ', ROWS, generate)
    assert ROWS == original
    assert calls[0]['original_question'] == '  Find noget på dansk.  '
    assert {r['uid'] for r in values} == {'ard:1','3cat:2'}
    assert values[1]['description'] is None
    assert values[0]['title'] != ROWS[0]['title']


@pytest.mark.parametrize('bad', ['missing','duplicate','unknown','invented_null','empty','extra','wrongtype'])
def test_rejects_untrustworthy_translation_results(bad):
    def generate(payload):
        result = translated(payload)
        rows = result['translations']
        if bad == 'missing':rows.pop()
        if bad == 'duplicate':rows[1]['uid']=rows[0]['uid']
        if bad == 'unknown':rows[0]['uid']='other:123'
        if bad == 'invented_null':rows[1]['description']='Invented detail'
        if bad == 'empty':rows[0]['title']=' '
        if bad == 'extra':rows[0]['url']='https://invented.example'
        if bad == 'wrongtype':return []
        return result
    with pytest.raises(ValueError):
        translate_programmes('Find programmes', ROWS, generate)


def test_batches_are_bounded_and_complete():
    rows = [{**ROWS[0],'uid':str(i),'description':'x'*4500} for i in range(7)]
    calls=[]
    def generate(payload):
        calls.append(payload)
        assert len(payload['programmes']) <= 3
        assert len(json.dumps(payload['programmes'],ensure_ascii=False)) <= 12000
        return translated(payload)
    assert len(translate_programmes('Find programmer',rows,generate)) == 7
    assert len(calls) == 7


def source_job(jobs):
    with patch('webui.server.threading.Thread'):
        source = jobs.start('Find programmer','bm25')
    jobs.lock.release()
    jobs.states[source].update(status='complete',finished=1)
    (jobs.root/source/'result.json').write_text(json.dumps({'question':'Find programmer','programmes':ROWS}))
    return source


def test_translation_is_bound_to_completed_search_cached_and_shares_slot(tmp_path):
    jobs=Jobs(tmp_path,tmp_path/'jobs')
    source=source_job(jobs)
    with patch('webui.server.threading.Thread'):
        translation=jobs.start_translation(source)
        assert jobs.start_translation(source) == translation
        assert jobs.start('new search') is None
    assert json.loads((jobs.root/translation/'request.json').read_text()) == {'source_question_job':source}
    assert jobs.states[translation]['kind']=='translation'
    jobs.lock.release()
    jobs.states[translation].update(status='error',finished=1)
    with patch('webui.server.threading.Thread'):
        assert jobs.start_translation(source) != translation
    jobs.lock.release()


@pytest.mark.parametrize('source', ['../secret','a'*32,None,{},[]])
def test_translation_rejects_missing_or_invalid_source(tmp_path,source):
    jobs=Jobs(tmp_path,tmp_path/'jobs')
    with pytest.raises(ValueError):jobs.start_translation(source)
    assert not jobs.lock.locked()


def test_translation_worker_uses_separate_module_and_releases_slot_on_failure(tmp_path):
    jobs=Jobs(tmp_path,tmp_path/'jobs')
    source=source_job(jobs)
    with patch('webui.server.threading.Thread'):
        translation=jobs.start_translation(source)
    with patch('webui.server.subprocess.run',side_effect=RuntimeError('model failure')) as run:
        jobs.execute(translation)
    assert 'webui.translation' in run.call_args.args[0]
    assert jobs.get(translation)['status']=='error'
    assert not jobs.lock.locked()
    assert json.loads((jobs.root/source/'result.json').read_text())['programmes']==ROWS


def test_http_translation_validates_origin_and_source_and_preserves_question(tmp_path):
    import threading
    from urllib.request import Request, urlopen
    from urllib.error import HTTPError
    from webui.server import ThreadingHTTPServer, Handler
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    server.jobs=Jobs(tmp_path,tmp_path/'jobs')
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base=f'http://127.0.0.1:{server.server_port}'
    try:
        for body, origin, code in [({'source_question_job':'../secret'},base,400),
                                  ({'source_question_job':'a'*32},'http://foreign.example',403),
                                  ([],base,400)]:
            with pytest.raises(HTTPError) as error:
                urlopen(Request(base+'/api/translations',data=json.dumps(body).encode(),headers={'Origin':origin}))
            assert error.value.code == code
        with patch.object(server.jobs, 'execute'):
            with urlopen(Request(base+'/api/questions',data=json.dumps({'question':'  Find programmer.  '}).encode())) as response:
                identifier=json.load(response)['id']
        saved=json.loads((server.jobs.root/identifier/'request.json').read_text())
        assert saved['question']=='  Find programmer.  '
        server.jobs.lock.release()
    finally:
        server.shutdown();server.server_close();thread.join()


@pytest.mark.parametrize('content', ['{"translations":[]}', '```json\n{"translations":[]}\n```'])
def test_parse_translation_accepts_only_json_or_a_single_complete_fence(content):
    from webui.translation import parse_translation
    assert parse_translation(content)=={"translations":[]}


@pytest.mark.parametrize('content', ['', 'Here is the result: {"translations":[]}', '```json\n{}\n``` extra'])
def test_parse_translation_rejects_empty_or_mixed_prose(content):
    from webui.translation import parse_translation
    with pytest.raises(ValueError):parse_translation(content)


def test_model_call_uses_explicit_danish_and_supported_thinking_level(monkeypatch):
    from models import llm
    calls=[]
    def chat(**kwargs):
        calls.append(kwargs)
        payload=json.loads(kwargs['messages'][1]['content'])
        return {'message':{'content':json.dumps(translated(payload))}}
    monkeypatch.setattr(llm.client,'chat',chat)
    result=translate_programmes('Find 3Cat-programmer med catalansk lyd under 30 minutter.',ROWS)
    assert len(result)==2
    assert calls[0]['think']=='low'
    assert 'Required output language: Danish (da)' in calls[0]['messages'][0]['content']



def test_titles_are_translated_separately_from_long_descriptions():
    def generate(payload):
        if payload['task']=='programme_text':
            return {'translations':[dict(row) for row in payload['programmes']]}
        assert payload['task']=='titles_only'
        assert all(row['description'] is None for row in payload['programmes'])
        return translated(payload)
    result=translate_programmes('Find programmer på dansk',ROWS,generate)
    assert result[0]['title']=='Translated '+ROWS[0]['title']
    assert result[0]['description']==ROWS[0]['description']



def test_model_receives_only_short_ids_and_plain_title_with_prefix_restored():
    calls=[]
    def generate(payload):
        calls.append(payload)
        assert {r['uid'] for r in payload['programmes']}=={'P1','P2'}
        if payload['task']=='titles_only':
            assert payload['programmes'][1]['title']=='De pel·lícula'
        return translated(payload)
    result=translate_programmes('Find programmer på dansk',ROWS,generate)
    assert result[1]['uid']=='3cat:2'
    assert result[1]['title']=='T1xC12 - Translated De pel·lícula'
    assert all('ard:1' not in json.dumps(call) and '3cat:2' not in json.dumps(call) for call in calls)
