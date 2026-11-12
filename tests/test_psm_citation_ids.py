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


def check(answer, records):
    from retrieval.bm25 import verify
    from eval.tracing import Trace
    return verify(answer,[{'movie':{'uid':uid,'title':title}} for uid,title in records],Trace('test'))


def test_embedded_short_title_does_not_require_its_own_citation():
    records=[('3cat:long',"T1xC11 - Hatl, hatl rock'n roll"),('3cat:short','T1xC11')]
    report=check("**T1xC11 - Hatl, hatl rock'n roll** [3cat:long]",records)
    assert report=={'cited':['3cat:long'],'invalid':[],'uncited':[]}


def test_separate_short_title_mention_still_needs_a_citation():
    report=check('T1xC11 - Long title [3cat:long].\nAlso try T1xC11.',
                 [('3cat:long','T1xC11 - Long title'),('3cat:short','T1xC11')])
    assert report['uncited']==['T1xC11']


def test_identical_titles_do_not_imply_every_record_was_mentioned():
    records=[('3cat:a','T1xC5'),('3cat:b','T1xC5'),('3cat:c','T1xC5')]
    assert check('T1xC5 [3cat:b]',records)['uncited']==[]
    assert check('T1xC5',records)['uncited']==['T1xC5']


def test_missing_long_title_citation_is_not_hidden_by_overlap():
    report=check('T1xC11 - Long title',[('3cat:long','T1xC11 - Long title'),('3cat:short','T1xC11')])
    assert report['uncited']==['T1xC11 - Long title']


def test_unknown_and_truncated_ids_are_still_invalid():
    report=check('T1xC11 - Long title [3cat:broken...]',
                 [('3cat:long','T1xC11 - Long title'),('3cat:short','T1xC11')])
    assert report['invalid']==['3cat:broken...']
    assert report['uncited']==['T1xC11 - Long title']


def test_title_inside_unrelated_word_is_not_a_mention():
    assert check('An update about nature.',[('ard:up','Up')])['uncited']==[]
    assert check('Try Up.',[('ard:up','Up')])['uncited']==['Up']
