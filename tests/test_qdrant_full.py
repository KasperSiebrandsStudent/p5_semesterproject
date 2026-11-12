import json
from pathlib import Path
import sqlite3
import pytest

from retrieval.embedding_contract import VectorCache, cache_key, document_text
from retrieval.qdrant_search import QdrantHybridSearch, dense_filter
from retrieval.catalogue_search import request_to_filled, InvalidSearch
from retrieval.hybrid_source import release_id
from retrieval.qdrant_store import point_id
from retrieval.embedding_contract import DIGEST
from retrieval.bm25_core import BM25


def test_embedding_cache_integrity_and_text_changes(tmp_path):
    path = tmp_path/'cache.sqlite'
    cache = VectorCache(path)
    a = cache_key('first')
    b = cache_key('second')
    assert a != b
    vector = [1.0]+[0.0]*1023
    cache.put_many([(a,vector)])
    cache.close()
    cache = VectorCache(path)
    assert cache.get(a) == vector
    assert cache.get(b) is None
    cache.db.execute('UPDATE vectors SET value=? WHERE key=?',(json.dumps([2.0]*1024),a))
    cache.db.commit()
    with pytest.raises(ValueError,match='Corrupt'):
        cache.get(a)
    cache.close()


def test_text_mapping_is_bounded_and_ignores_raw():
    text = document_text({'title':'a'*2000,'description':'b'*20000,'categories':['c'*1000],
                          'raw':'secret','streams':['not-for-embedding']})
    assert len(text) == 1000+8500+500+2
    assert 'secret' not in text and 'not-for-embedding' not in text


def test_typed_filter_translation():
    checked = request_to_filled({'query':'birds','filters':{'source':'ard','audio_language':'de',
        'subtitle_language':'en','category':'Nature','max_duration_minutes':30,'max_age_rating':12}})
    conditions = dense_filter(checked,'ard')['must']
    assert {'key':'duration_s','range':{'lte':1800}} in conditions
    assert {'key':'age_min','range':{'lte':12}} in conditions
    assert {'key':'filter_categories','match':{'value':'nature'}} in conditions
    assert {'key':'filter_subtitle_languages','match':{'value':'en'}} in conditions


def search_fixture():
    rows=[{'id':f'{p}:1','uid':f'{p}:1','source_psm':p,'content_scope':'vod','title':'Nature birds',
           'duration_s':600,'audio_languages':['de'],'categories':['Nature']} for p in ('ard','3cat')]
    search=QdrantHybridSearch.__new__(QdrantHybridSearch)
    search.indexes={p:BM25([r],field_config={'title':{'method':'bm25'}}) for p,r in zip(('ard','3cat'),rows)}
    search.by_uid={r['uid']:r for r in rows}
    search.release={'release':'test'}
    search.manifest={'collection':'test'}
    class Encoder:
        def encode(self,texts): return [[1.0]]
    class Store:
        def __init__(self): self.requests=[];self.corrupt=False
        def request(self,method,path,body):
            self.requests.append(body)
            must=body['filter']['must']
            # Emulate server-side filtering, including a conflicting source condition.
            sources=[c['match']['value'] for c in must if c['key']=='source_psm']
            if len(set(sources)) != 1: return {'points':[]}
            row=next(r for r in rows if r['source_psm']==sources[0])
            return {'points':[{'id':point_id(row),'score':1,'payload':{'uid':row['uid'],
              'source_release':'wrong' if self.corrupt else 'test','model_digest':DIGEST}}]}
    search.store,search.encoder=Store(),Encoder()
    return search


def test_source_filter_goes_to_dense_before_candidate_limit():
    search=search_fixture()
    result=search.search_request({'query':'birds','filters':{'source':'ard'}})
    assert not result['3cat'] and len(result['ard']) == 1
    assert all({'key':'source_psm','match':{'value':'ard'}} in r['filter']['must'] for r in search.store.requests)
    assert all('filter' in r and r['limit'] >= 50 for r in search.store.requests)


def test_pinned_release_mismatch_fails_closed():
    search=search_fixture();search.store.corrupt=True
    with pytest.raises(ValueError,match='pinned source'):
        search.search_request({'query':'birds'})


def test_invalid_request_never_drops_conditions():
    search=search_fixture()
    for request in ({'filters':{'source':'3'}},{'filters':{'made_up':'x'}},
                    {'filters':{'content_scope':'live'}},{'filters':{'max_duration_minutes':True}}):
        with pytest.raises(InvalidSearch): search.search_request(request)
    assert not search.store.requests


def test_filter_only_does_not_call_encoder_or_qdrant():
    search=search_fixture()
    result=search.search_request({'filters':{'source':'ard'}})
    assert result['ard'] and not result['3cat']
    assert not search.store.requests
    assert search.last_query['retrieval_mode']=='bm25-filter-only'


def test_invalid_release_path():
    with pytest.raises(ValueError): release_id('../current')


def test_candidate_failure_cannot_publish_pointer(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from retrieval import hybrid_release as module
    (tmp_path/'report.json').write_text(json.dumps({'status':'passed'}))
    (tmp_path/'controls.json').write_text(json.dumps({'status':'failed','source_release':'r','collection':'c'}))
    search=SimpleNamespace(release={'release':'r'},manifest={'collection':'c','files':{}})
    monkeypatch.setattr(module,'QdrantHybridSearch',lambda path:search)
    class Store:
        def _put_json(self,*args): raise AssertionError('Must not switch pointer')
    with pytest.raises(ValueError,match='acceptance'):
        module.publish(tmp_path,Store(),activate=True)


def test_upload_failure_preserves_pointer(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from retrieval import hybrid_release as module
    (tmp_path/'report.json').write_text(json.dumps({'status':'passed'}))
    (tmp_path/'controls.json').write_text(json.dumps({'status':'passed','source_release':'r','collection':'c'}))
    search=SimpleNamespace(release={'release':'r'},manifest={'collection':'c','files':{}})
    monkeypatch.setattr(module,'QdrantHybridSearch',lambda path:search)
    class Store:
        bucket='ebu'
        def __init__(self): self.client=self
        def fput_object(self,*args): raise OSError('Simulated upload failure')
        def _put_json(self,*args): raise AssertionError('Must not switch pointer')
    with pytest.raises(OSError,match='Simulated'):
        module.publish(tmp_path,Store(),activate=True)


def test_backend_is_explicit_and_defaults_to_bm25(monkeypatch):
    from retrieval.catalogue_search import CatalogueSearch
    monkeypatch.delenv('VOD_RETRIEVAL_BACKEND',raising=False)
    assert CatalogueSearch().vod_backend=='bm25'
    with pytest.raises(InvalidSearch): CatalogueSearch(vod_backend='unknown')
    monkeypatch.setenv('VOD_RETRIEVAL_BACKEND','qdrant-hybrid')
    assert CatalogueSearch().vod_backend=='qdrant-hybrid'


def test_retrieval_component_timings_measure_calls_without_double_counting(monkeypatch):
    import retrieval.qdrant_search as module
    search=search_fixture()
    class Clock:
        now=0.0
        def __call__(self):return self.now
    clock=Clock()
    monkeypatch.setattr(module.time,'monotonic',clock)
    original_encode, original_store=search.encoder.encode,search.store.request
    original_lexical, original_fusion=module.run_query,module.reciprocal_rank_fusion
    def encode(*a,**kw):
        clock.now+=.3
        return original_encode(*a,**kw)
    def store(*a,**kw):
        clock.now+=.2
        return original_store(*a,**kw)
    def lexical(*a,**kw):
        clock.now+=.05
        return original_lexical(*a,**kw)
    def fusion(*a,**kw):
        clock.now+=.1
        return original_fusion(*a,**kw)
    monkeypatch.setattr(search.encoder,'encode',encode)
    monkeypatch.setattr(search.store,'request',store)
    monkeypatch.setattr(module,'run_query',lexical)
    monkeypatch.setattr(module,'reciprocal_rank_fusion',fusion)
    search.search_request({'query':'birds'})
    components=search.last_query['components_seconds']
    assert components['query_embedding']==pytest.approx(.3)
    assert components['qdrant_search']==pytest.approx(.4)
    assert components['bm25_search']==pytest.approx(.1)
    assert components['hybrid_rank_fusion']==pytest.approx(.2)
    assert sum(components.values())==pytest.approx(search.last_query['elapsed_seconds'])


def test_filter_only_reports_embedding_and_qdrant_as_not_used():
    search=search_fixture()
    search.search_request({'filters':{'source':'ard'}})
    parts=search.last_query['components_seconds']
    assert parts['query_embedding'] is None
    assert parts['qdrant_search'] is None
    assert parts['hybrid_rank_fusion'] is None
    assert parts['bm25_search']>=0
