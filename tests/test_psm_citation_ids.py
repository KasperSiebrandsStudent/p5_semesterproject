import json
from retrieval.bm25 import canonicalize_psm_citations

def context(uid='3cat:dvbi+api:crid://example/1', source_id='crid://example/1'):
    return f'- [{uid}] '+json.dumps({'source_psm':'3cat','source_id':source_id})

def test_exact_source_id_expands_without_changing_prose_or_url():
    answer='Title [crid://example/1] https://example/1'
    assert canonicalize_psm_citations(answer, context()) == 'Title [3cat:dvbi+api:crid://example/1] https://example/1'

def test_complete_and_unknown_citations_unchanged():
    answer='[3cat:dvbi+api:crid://example/1] [unknown:id]'
    assert canonicalize_psm_citations(answer, context()) == answer

def test_ambiguous_source_id_is_not_guessed():
    data=context()+'\n'+context(uid='other:1')
    assert canonicalize_psm_citations('[crid://example/1]',data) == '[crid://example/1]'

def test_non_psm_context_unchanged():
    assert canonicalize_psm_citations('[crid://example/1]', '- [x] An old movie') == '[crid://example/1]'
