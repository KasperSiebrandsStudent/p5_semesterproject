"""Offline HTTP scripts exercise the actual collector, including its saved evidence."""
import datetime as dt
from email.utils import format_datetime
import http.client
import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def ard(tmp_path, monkeypatch):
    collectors = Path(__file__).resolve().parents[1] / 'data/collectors'
    # The override permits checking the regression against the original revision.
    import os
    source = Path(os.environ.get('ARD_COLLECTOR_UNDER_TEST', collectors / 'ard.py'))
    monkeypatch.setenv('P5_REFRESH_ROOT', str(tmp_path))
    monkeypatch.syspath_prepend(str(collectors))
    spec = importlib.util.spec_from_file_location('ard_under_test', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Response:
    def __init__(self, status=200, body=None, headers=None, read_error=None):
        self.status = status
        self.body = body if body is not None else {}
        self.headers = headers or {}
        self.read_error = read_error

    def getheader(self, name):
        return self.headers.get(name)

    def read(self):
        if self.read_error:
            raise self.read_error
        return self.body.encode() if isinstance(self.body, str) else json.dumps(self.body).encode()


def run_collector(ard, tmp_path, monkeypatch, responses, item_count=1):
    api = ard.API
    category = api + '/page-gateway/pages/ard/editorial/test'
    items = [api + f'/page-gateway/pages/ard/item/{i}' for i in range(item_count)]
    script = [Response(body='User-agent: *\nAllow: /\n'),
              Response(body={'widgets': [{'teasers': [{'longTitle': 'Test', 'links': {'target': {'href': category}}}]}]}),
              Response(body={'widgets': [{'teasers': [{'id': str(i), 'links': {'target': {'href': url}}}
                                                     for i, url in enumerate(items)]}]}), *responses]
    requested, sleeps = [], []

    class Connection:
        def request(self, method, path, headers):
            requested.append(path)

        def getresponse(self):
            assert script, 'Unexpected network request'
            response = script.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

        def close(self):
            pass

    monkeypatch.setattr(ard.http.client, 'HTTPSConnection', lambda *a, **k: Connection())
    monkeypatch.setattr(ard.time, 'sleep', sleeps.append)
    # Mapping itself is tested separately; keep the HTTP fixture minimal.
    monkeypatch.setattr(ard, 'normalize', lambda detail, row, file: {'id': row['source_id']})
    out = tmp_path / 'harvest'
    code = ard.main(['--out', str(out)])
    return code, json.loads((out / 'progress.json').read_text()), \
        json.loads((out / 'katalog.json').read_text()), \
        [json.loads(line) for line in (out / 'requests.jsonl').read_text().splitlines()], \
        json.loads((out / 'unverified.json').read_text()), requested, sleeps


def test_500_then_success_is_verified_with_both_attempts_saved(ard, tmp_path, monkeypatch):
    code, progress, rows, logs, failures, _, sleeps = run_collector(
        ard, tmp_path, monkeypatch, [Response(500), Response()])
    assert code == 0 and progress['completed'] and progress['failures'] == 0
    assert rows[0]['detail_status'] == 'verified' and not failures
    assert [log['status'] for log in logs[-2:]] == [500, 200]
    assert all((tmp_path / 'harvest' / log['file']).exists() for log in logs)
    assert 5 in sleeps


def test_incomplete_body_is_retried(ard, tmp_path, monkeypatch):
    code, progress, rows, logs, _, _, _ = run_collector(
        ard, tmp_path, monkeypatch, [Response(read_error=http.client.IncompleteRead(b'partial', 5)), Response()])
    assert code == 0 and progress['completed']
    assert rows[0]['detail_status'] == 'verified'
    assert len(logs) == 5 and 'error' in logs[-2]


def test_network_failure_is_retried(ard, tmp_path, monkeypatch):
    code, _, rows, logs, _, _, _ = run_collector(
        ard, tmp_path, monkeypatch, [ConnectionResetError('reset'), Response()])
    assert code == 0 and rows[0]['detail_status'] == 'verified'
    assert logs[-2]['status'] is None and 'error' in logs[-2]


@pytest.mark.parametrize('status', [401, 403])
def test_auth_errors_stop_instead_of_skipping_programmes(ard, tmp_path, monkeypatch, status):
    code, progress, rows, logs, _, requested, _ = run_collector(
        ard, tmp_path, monkeypatch, [Response(status), Response()], item_count=2)
    assert code == 1 and not progress['completed']
    assert str(status) in progress['stop_reason']
    assert len(requested) == 4 and logs[-1]['status'] == status
    assert all(row.get('detail_status') != 'verified' for row in rows)


def test_exhausted_500_is_failed_and_keeps_response_reference(ard, tmp_path, monkeypatch):
    code, progress, rows, logs, failures, _, _ = run_collector(
        ard, tmp_path, monkeypatch, [Response(500) for _ in range(4)])
    assert code == 0 and progress['completed'] and progress['failures'] == 1
    assert rows[0]['detail_status'] == 'failed'
    assert failures[0]['retries'] == 3
    assert failures[0]['source_file'] == logs[-1]['file']
    assert (tmp_path / 'harvest' / failures[0]['source_file']).exists()


def test_404_is_unavailable_without_claiming_retries(ard, tmp_path, monkeypatch):
    _, progress, rows, logs, failures, _, _ = run_collector(ard, tmp_path, monkeypatch, [Response(404)])
    assert progress['failures'] == 1 and rows[0]['detail_status'] == 'unavailable'
    assert failures[0]['retries'] == 0
    assert failures[0]['source_file'] == logs[-1]['file']


def test_long_retry_after_stops_instead_of_retrying_early(ard, tmp_path, monkeypatch):
    code, progress, _, logs, _, requested, sleeps = run_collector(
        ard, tmp_path, monkeypatch, [Response(429, headers={'Retry-After': '600'}), Response()])
    assert code == 1 and not progress['completed']
    assert 'Retry-After' in progress['stop_reason']
    assert len(requested) == 4 and logs[-1]['status'] == 429
    assert not any(wait >= 120 for wait in sleeps)


def test_retry_after_seconds_and_http_date(ard):
    now = dt.datetime(2026, 11, 10, 12, 0, tzinfo=dt.timezone.utc)
    assert ard.backoff(0, '17', now=now) == 17
    assert ard.backoff(0, format_datetime(now + dt.timedelta(seconds=30), usegmt=True), now=now) == 30
    assert ard.backoff(2, 'invalid', now=now) == 20


def test_ten_exhausted_details_stop_the_harvest(ard, tmp_path, monkeypatch):
    code, progress, rows, _, failures, requested, _ = run_collector(
        ard, tmp_path, monkeypatch, [Response(503) for _ in range(40)], item_count=11)
    assert code == 1 and not progress['completed']
    assert len(failures) == 10 and len(requested) == 43
    assert sum(row.get('detail_status') == 'failed' for row in rows) == 10


@pytest.mark.parametrize('asset_type', ['PERMANENT_LIVESTREAM', 'EVENT_LIVESTREAM'])
def test_verified_live_is_excluded_without_becoming_a_failure(ard, tmp_path, monkeypatch, asset_type):
    body={'coreAssetType':asset_type,'widgets':[{'type':'player_live','id':'0'}]}
    code, progress, rows, _, failures, _, _=run_collector(ard,tmp_path,monkeypatch,[Response(body=body)])
    assert code==0 and progress['completed'] and progress['failures']==0
    assert progress['excluded_live']==1 and progress['verified_details']==0
    assert rows[0]['detail_status']=='excluded_live' and not failures
    from data.collectors.ard_quality import validate_exceptions
    assert validate_exceptions(tmp_path/'harvest',progress)['excluded_live']==1


def test_live_exclusion_requires_matching_identity_and_unambiguous_player():
    from data.collectors.ard_quality import live_exclusion
    for body in [
        {'coreAssetType':'EVENT_LIVESTREAM','widgets':[]},
        {'coreAssetType':'EVENT_LIVESTREAM','widgets':[{'type':'player_live','id':'wrong'}]},
        {'coreAssetType':'EVENT_LIVESTREAM','widgets':[{'type':'player_live','id':'id'},{'type':'player_ondemand','id':'id'}]},
        {'widgets':[{'type':'player_live','id':'id'}]},
    ]:
        assert live_exclusion(body,'id','raw/000001.json') is None
