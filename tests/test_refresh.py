import json
import os
from pathlib import Path
from unittest.mock import patch
import pytest

from data import refresh as module
from data.minio_store import MinioStore
from test_minio_integration import ObjectStore


def test_incomplete_source_cannot_pass(tmp_path):
    cat=tmp_path/'raw/3cat/search';cat.mkdir(parents=True)
    ard=tmp_path/'raw/ard';ard.mkdir(parents=True)
    (cat/'katalog_fuldt_status.json').write_text(json.dumps({'traversal_completed':False}))
    (cat/'katalog_beriget_status.json').write_text(json.dumps({'attempt_completed':True}))
    (ard/'progress.json').write_text(json.dumps({'completed':True,'failures':0}))
    with pytest.raises(ValueError,match='incomplete'):
        module.check_source_states(tmp_path)


def test_count_drop_blocks_activation():
    with pytest.raises(ValueError,match='threshold'):
        module.check_counts({'3cat':100,'ard':100},{'3cat':79,'ard':100})


def test_resume_capture_preserves_observation_timestamps(tmp_path):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    run='20261110T170841Z-abc7054e5f58'
    prefix=f'refresh-runs/{run}/'
    raw={
        'raw/3cat/search/katalog_fuldt_status.json':{'traversal_completed':True},
        'raw/3cat/search/katalog_beriget_status.json':{'attempt_completed':True},
        'raw/ard/progress.json':{'discovery_completed':True,'completed':True},
        'raw/ard/requests.jsonl':{'fetched_at':'2026-11-10T17:10:00Z'},
    }
    store=MinioStore.__new__(MinioStore);store.bucket='ebu';store.client=ObjectStore()
    store.client.objects[prefix+'report.json']=json.dumps({'run':run,'status':'failed','partial_raw_archived':True,
        'started_at':datetime.now(timezone.utc).isoformat()}).encode()
    store.client.objects.update({prefix+name:json.dumps(value).encode() for name,value in raw.items()})
    store.client.list_objects=lambda bucket,prefix,recursive:[SimpleNamespace(object_name=key)
        for key in store.client.objects if key.startswith(prefix)]
    result=module.restore_capture(store,run,tmp_path)
    assert result['objects_restored']==4 and result['observation_timestamps_preserved']
    assert json.loads((tmp_path/'raw/ard/requests.jsonl').read_text())['fetched_at']=='2026-11-10T17:10:00Z'
    with pytest.raises(ValueError,match='Invalid saved'):
        module.restore_capture(store,'../different',tmp_path)


@pytest.mark.parametrize('failure_stage',['none','index','ard'])
def test_refresh_only_switches_pointer_after_index_verification(tmp_path,monkeypatch,failure_stage):
    tools=tmp_path/'tools';tools.mkdir()
    (tools/'threecat_service_seed.xml').write_text('<seed/>')
    (tools/'schema.json').write_text('{}')
    monkeypatch.setattr(module,'TOOLS',tools)
    rows=[{'id':f'{p}:1','source_psm':p,'source_id':'1','content_scope':'vod',
           'recommendation_eligible':True,'title':'Nature programme','description':'Forest birds',
           'duration_s':900,'audio_languages':['de']} for p in ['3cat','ard']]
    baseline=tmp_path/'baseline';baseline.mkdir()
    (baseline/'catalogue.jsonl').write_text('\n'.join(json.dumps(r) for r in rows))
    (baseline/'schema.json').write_text('{}')
    store=MinioStore.__new__(MinioStore);store.bucket='ebu';store.client=ObjectStore()

    def fake_execute(argv,env,check):
        root=Path(env['P5_REFRESH_ROOT']);name=Path(argv[1]).name
        if name=='threecat.py':
            target=root/'raw/3cat/search';target.mkdir()
            (target/'katalog_fuldt_status.json').write_text(json.dumps({'traversal_completed':True}))
        elif name=='threecat_enrich.py':
            (root/'raw/3cat/search/katalog_beriget_status.json').write_text(json.dumps({'attempt_completed':True}))
        else:
            target=root/'raw/ard';target.mkdir()
            (target/'progress.json').write_text(json.dumps({'completed':True,'failures':int(failure_stage=='ard')}))
            (target/'katalog.json').write_text('[]')
    def fake_normalize(root,as_of):
        target=root/'normalized';target.mkdir()
        path=target/'katalog_normaliseret.jsonl'
        path.write_bytes((baseline/'catalogue.jsonl').read_bytes())
        return path
    monkeypatch.setattr(module.subprocess,'run',fake_execute)
    monkeypatch.setattr(module,'normalize',fake_normalize)
    monkeypatch.setattr(module,'MinioStore',lambda:store)
    pointer='releases/psm-daily/current.json'
    with patch.dict(os.environ,{'P5_SOURCE_ACCESS_CONFIRMED':'true','CATALOG_FORMAT':'psm-jsonl',
                                'MINIO_DATASET':'baseline'},clear=True):
        store.publish_dataset(baseline)
        previous={'dataset':'baseline','release':'previous'}
        store._put_json(pointer,previous)
        original=store.client.objects[pointer]
        if failure_stage=='ard':
            monkeypatch.setattr(module,'build',lambda *a,**k: pytest.fail('An incomplete source must not build an index'))
            with pytest.raises(ValueError,match='ARD traversal/details incomplete'):
                module.refresh(tmp_path/'runs')
            assert store.client.objects[pointer]==original
            report_key=next(k for k in store.client.objects if k.endswith('/report.json'))
            report=json.loads(store.client.objects[report_key])
            assert report['status']=='failed' and report['activated'] is False
        elif failure_stage=='index':
            monkeypatch.setattr(module,'build',lambda *a,**k: (_ for _ in ()).throw(ValueError('index failure')))
            with pytest.raises(ValueError,match='index failure'):
                module.refresh(tmp_path/'runs')
            assert store.client.objects[pointer]==original
        else:
            report=module.refresh(tmp_path/'runs')
            assert report['activated']
            assert store.client.objects[pointer]!=original
            assert list(store.client.objects)[-1].endswith('/report.json')
            from retrieval.release import load_current
            catalogue,indexes,release=load_current(store=store,cache_root=tmp_path/'release-cache')
            assert set(indexes)=={'3cat','ard'}
            assert release['dataset']==report['release']['dataset']
