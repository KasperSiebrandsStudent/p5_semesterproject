from unittest.mock import patch
import pytest


def test_decision_yaml_defaults_and_explicit_overrides(monkeypatch):
    from models import decision
    monkeypatch.setitem(decision.DECISION_CONFIG,'num_predict',12)
    monkeypatch.setitem(decision.DECISION_CONFIG,'think','low')
    with patch.object(decision.client,'list',return_value={'models':[{'model':decision.FUNCTIONGEMMA_MODEL}]}):
        configured=decision.DecisionModel()
        explicit=decision.DecisionModel(num_predict=42,think=None)
    assert (configured.num_predict,configured.think)==(12,'low')
    assert (explicit.num_predict,explicit.think)==(42,None)


@pytest.mark.parametrize('value',[None,'','   ',False,{},[]])
def test_rrf_rejects_unidentified_records(value):
    from retrieval.fusion import reciprocal_rank_fusion
    with pytest.raises(ValueError,match='nonempty'):
        reciprocal_rank_fusion([(1.0,{'uid':value,'id':value,'title':'Unidentified'})])


def test_rrf_fallback_and_numeric_zero_have_stable_distinct_ids():
    from retrieval.fusion import reciprocal_rank_fusion
    records=[{'uid':'','id':'fallback','title':'A'},{'id':0,'title':'B'}]
    result=reciprocal_rank_fusion([(1.0,r) for r in records])
    assert {r['title'] for _,r in result}=={'A','B'}


def test_psm_generated_tools_preserve_live_and_provider_constraints():
    from data.catalogs import catalog_format
    if catalog_format()!='psm-jsonl':pytest.skip('PSM contract only')
    from models.tool import SEARCH_TOOL
    properties=SEARCH_TOOL['function']['parameters']['properties']
    assert {'source','audio_language','subtitle_language','max_duration_minutes','content_scope','live_kind'}<=properties.keys()
    assert properties['source']['enum']==['3cat','ard']
    assert SEARCH_TOOL['function']['parameters']['additionalProperties'] is False


def test_bm25_artifacts_reject_changed_yaml_before_unpickling(tmp_path,monkeypatch):
    from test_build_index import setup_catalogue
    import retrieval.build_index as module
    import json
    setup_catalogue(tmp_path,monkeypatch)
    output=tmp_path/'indexes'
    module.build(output)
    manifest=json.loads((output/'manifest.json').read_text())
    assert 'config/bm25.yaml' in manifest['code_sha256']
    original=module.sha256
    monkeypatch.setattr(module,'sha256',lambda path: '0'*64 if path==module.ROOT/'config/bm25.yaml' else original(path))
    with pytest.raises(ValueError,match='code version mismatch'):
        module.load_indexes(output,manifest['catalogue_sha256'])


def test_dense_encoder_uses_real_bounded_batches():
    from retrieval.dense import OllamaEncoder
    class Client:
        def __init__(self):self.batches=[]
        def embed(self,model,input):
            self.batches.append(input)
            return {'embeddings':[[1.,0.] for _ in input]}
    encoder=OllamaEncoder('bge-m3');encoder.client=Client()
    vectors=encoder.encode(['a','b','c','d','e'],batch_size=2)
    assert list(map(len,encoder.client.batches))==[2,2,1]
    assert vectors.shape==(5,2)


def test_rrf_config_default_and_explicit_override(monkeypatch):
    import retrieval.fusion as module
    monkeypatch.setattr(module,'DEFAULT_RRF_K',0)
    records=[(1.0,{'uid':'ard:1'})]
    assert module.reciprocal_rank_fusion(records)[0][0]==1.0
    assert module.reciprocal_rank_fusion(records,k=60)[0][0]==pytest.approx(1/61)
    with pytest.raises(ValueError,match='nonnegative'):
        module.reciprocal_rank_fusion(records,k=-1)


def test_dense_cache_directory_is_taken_from_yaml(tmp_path,monkeypatch):
    from test_build_index import setup_catalogue
    import retrieval.bm25 as module
    import retrieval.dense as dense
    setup_catalogue(tmp_path,monkeypatch)
    monkeypatch.delenv('INDEX_DIR',raising=False)
    cache=tmp_path/'custom-dense-cache'
    original=module.load_yaml
    monkeypatch.setattr(module,'load_yaml',lambda name: dict(original(name),cache_dir=str(cache)) if name=='dense.yaml' else original(name))
    seen=[]
    class Retriever:
        def __init__(self,*args,**kwargs):seen.append(kwargs['cache_path'])
        def prepare(self):return self
    monkeypatch.setattr(dense,'BGERetriever',Retriever)
    module.BM25Search(dense=True)
    assert len(seen)==2 and all(path.parent==cache for path in seen)
