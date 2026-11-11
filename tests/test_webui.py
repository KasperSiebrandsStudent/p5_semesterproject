import json
from pathlib import Path
import subprocess
import threading
from unittest.mock import patch
import urllib.request
import urllib.error

from webui.server import Jobs, Handler, ThreadingHTTPServer


def test_timeout_releases_slot(tmp_path):
    jobs=Jobs(tmp_path,tmp_path/'jobs',timeout=1)
    identifier='a'*32
    directory=jobs.root/identifier
    directory.mkdir()
    jobs.states[identifier]={'status':'running','started':0}
    jobs.lock.acquire()
    with patch('webui.server.subprocess.run',side_effect=subprocess.TimeoutExpired('worker',1)):
        jobs.execute(identifier)
    assert jobs.get(identifier)['status']=='error'
    assert not jobs.lock.locked()
    assert '1 sekunder' in jobs.get(identifier)['error']


def test_one_job_at_a_time_and_invalid_id(tmp_path):
    jobs=Jobs(tmp_path,tmp_path/'jobs')
    with patch('webui.server.threading.Thread'):
        first=jobs.start('a valid question')
        assert jobs.start('another question') is None
    assert jobs.get(first)['status']=='running'
    assert jobs.get('../request.json') is None
    assert jobs.get('b'*32) is None
    jobs.lock.release()


def test_api_rejects_foreign_origin_and_invalid_question(tmp_path):
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    server.jobs=Jobs(tmp_path,tmp_path/'jobs')
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    url=f'http://127.0.0.1:{server.server_port}'
    try:
        for question, origin, expected in [('hello','http://other.example',403),('',url,400),('x'*1501,url,400)]:
            req=urllib.request.Request(url+'/api/questions',data=json.dumps({'question':question}).encode(),headers={'Origin':origin,'Content-Type':'application/json'})
            try:urllib.request.urlopen(req)
            except urllib.error.HTTPError as error:assert error.code==expected
            else:raise AssertionError('Request should have failed')
        with urllib.request.urlopen(url+'/') as response:
            assert response.status==200
            assert b'Catalogue Explorer' in response.read()
            assert "frame-ancestors 'none'" in response.headers['Content-Security-Policy']
    finally:
        server.shutdown();server.server_close();thread.join()


def test_backend_is_pinned_in_request_and_unknown_backend_rejected(tmp_path):
    import pytest
    jobs=Jobs(tmp_path,tmp_path/'jobs')
    with pytest.raises(ValueError,match='backend'):
        jobs.start('question','unknown')
    assert not jobs.lock.locked()
    with patch('webui.server.threading.Thread'):
        identifier=jobs.start('question','qdrant-hybrid')
    assert json.loads((jobs.root/identifier/'request.json').read_text())['backend']=='qdrant-hybrid'
    jobs.lock.release()


def test_progress_records_skipped_steps_and_times():
    from webui.progress import Progress
    ticks=[0]
    values=[]
    progress=Progress(lambda data: values.append(json.loads(json.dumps(data))),clock=lambda:ticks[0])
    ticks[0]=2;progress.phase('Route query')
    ticks[0]=3;progress.phase('Direct answer')
    ticks[0]=6;progress.finish()
    final=values[-1]
    assert final['steps'][0]['seconds']==2
    assert final['steps'][1]['seconds']==1
    assert final['steps'][2]['status']=='skipped'
    assert final['steps'][3]['seconds']==3
    assert final['steps'][4]['status']=='skipped'
    assert not any(s['status']=='running' for s in final['steps'])


def test_ui_backend_source_mismatch_fails_before_query(tmp_path):
    import pytest
    from webui.worker import load_backend
    with patch('retrieval.hybrid_source.validate',return_value=({'counts':{'ard':2}}, {}, {})):
        with pytest.raises(ValueError,match='counts mismatch'):
            load_backend(tmp_path,'bm25',{'release':'pinned','counts':{'ard':1}})
    with pytest.raises(ValueError,match='backend'):
        load_backend(tmp_path,'unknown',{})
