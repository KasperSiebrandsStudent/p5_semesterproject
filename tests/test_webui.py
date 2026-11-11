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
