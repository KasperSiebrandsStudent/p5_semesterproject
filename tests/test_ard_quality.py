import hashlib
import json
from pathlib import Path

import pytest

from data.collectors.ard_quality import POLICY, quarantine_failure, validate_exceptions


def quarantine_fixture(root):
    rule=json.loads(POLICY.read_text())['items'][0]
    identifier=rule['source_id']
    url='https://api.ardmediathek.de/page-gateway/pages/swr/item/'+identifier
    (root/'raw').mkdir()
    logs=[]
    for i in range(1,5):
        file=f'raw/{i:06d}.json';(root/file).write_bytes(b'')
        logs.append({'file':file,'url':url,'kind':'programme','status':500,
                     'bytes':0,'sha256':hashlib.sha256(b'').hexdigest()})
    (root/'requests.jsonl').write_text('\n'.join(json.dumps(r) for r in logs))
    record=quarantine_failure(identifier,500,4,logs[-1]['file'],url)
    (root/'quarantine.json').write_text(json.dumps([record]))
    (root/'katalog.json').write_text(json.dumps([{'source_id':identifier,'detail_status':'quarantined'}]))
    return record,logs


def test_only_the_approved_id_status_and_exhausted_attempts_are_allowed():
    rule=json.loads(POLICY.read_text())['items'][0]
    for identifier,status,attempts in [('different',500,4),(rule['source_id'],503,4),(rule['source_id'],500,3),
                                      (rule['source_id'],401,4),(rule['source_id'],429,4)]:
        assert quarantine_failure(identifier,status,attempts,'raw/000004.json','https://example.invalid') is None


def test_quarantine_requires_actual_logged_retry_evidence(tmp_path):
    record,logs=quarantine_fixture(tmp_path)
    progress={'quarantined_details':1,'excluded_live':0}
    assert validate_exceptions(tmp_path,progress)['quarantine']==[record]
    (tmp_path/'requests.jsonl').write_text(json.dumps(logs[-1]))
    with pytest.raises(ValueError,match='retry evidence'):
        validate_exceptions(tmp_path,progress)


def test_tampered_response_and_unapproved_extra_item_are_rejected(tmp_path):
    record,_=quarantine_fixture(tmp_path)
    (tmp_path/record['source_file']).write_bytes(b'changed')
    with pytest.raises(ValueError,match='evidence mismatch'):
        validate_exceptions(tmp_path,{'quarantined_details':1})
    (tmp_path/'quarantine.json').write_text(json.dumps([record,dict(record,source_id='different')]))
    with pytest.raises(ValueError,match='item limit'):
        validate_exceptions(tmp_path,{'quarantined_details':2})
