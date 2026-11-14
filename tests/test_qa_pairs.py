from copy import deepcopy
import json
from pathlib import Path

import pytest

from eval.qa_pairs import assess, build_oracles, canonical, satisfies, summary, validate_suite


def test_suite_counts_ids_and_numeric_constraints():
    suite = json.loads((Path(__file__).parents[1]/'eval/psm_qa_pairs_v1.json').read_text())
    validate_suite(suite)
    assert len(suite['pairs']) == 25
    invalid = deepcopy(suite)
    invalid['pairs'][1]['id'] = invalid['pairs'][0]['id']
    with pytest.raises(ValueError, match='Duplicate'):
        validate_suite(invalid)


def test_metadata_oracle_preserves_zero_and_rejects_unknown_values():
    assert satisfies({'age_min':0}, {'max_age_rating':6})
    for value in (None, True, float('nan'), -1):
        assert not satisfies({'age_min':value}, {'max_age_rating':6})
    assert satisfies({'duration_s':6}, {'max_duration_minutes':.1})
    assert not satisfies({'duration_s':7}, {'max_duration_minutes':.1})
    assert not satisfies({'audio_languages':[]}, {'audio_language':'ca'})
    assert not satisfies({'subtitle_languages':None}, {'subtitle_language':'en'})


def test_numeric_strings_compare_by_value_without_bool_coercion():
    assert canonical({'max_duration_minutes':'30.0','content_scope':'vod'}) == {'max_duration_minutes':30}
    with pytest.raises(ValueError, match='Boolean'):
        canonical({'max_age_rating':True})


def test_negative_title_oracle_cannot_silently_assume_absence():
    suite = {'pairs':[{'id':'negative','kind':'absent_title','expected':{
        'title':'Not Here','filters':{}},'reference_fixture':{}}]}
    rows = [{'uid':'one','title':'A different title'}]
    oracle = build_oracles(suite,rows,lambda row:row['title'])
    assert oracle['negative']['exact_title_absence_verified'] is True
    rows.append({'uid':'two','title':'Not Here'})
    with pytest.raises(ValueError, match='Negative title'):
        build_oracles(suite,rows,lambda row:row['title'])


def test_stale_counts_and_missing_title_fixtures_fail_preflight():
    pair = {'id':'fixture','kind':'title','expected':{'title':'Target','filters':{},
            'must_retrieve_any_of':['missing']},'reference_fixture':{}}
    with pytest.raises(ValueError, match='Known title'):
        build_oracles({'pairs':[pair]},[],lambda row:row['title'])
    pair['expected']['must_retrieve_any_of'] = []
    pair['reference_fixture']['metadata_eligible_count'] = 2
    with pytest.raises(ValueError, match='count drift'):
        build_oracles({'pairs':[pair]},[],lambda row:row['title'])


def topic_fixture():
    pair = {'kind':'topic','expected':{'tool':'search_db','filters':{},'query_requirement':'preserve_topic'},
            'manual_review':{'judgments':[]}}
    result = {'question':'nature','backend':'qdrant-hybrid','metadata':{'commit':'pinned'},
              'language':{'answer_language':'en'},'route':{'tool':'search_db','query':'nature','filters':{}},
              'programmes':[],'answer':'','checks':{},'request_trace':{'events':[
                  {'id':'original','data':{'question':'nature'}},
                  {'id':'applied-route','data':{'tool':'search_db','query':'nature'}},
                  {'id':'database-request','data':{'query':'nature','filters':{}}},
                  {'id':'embedding-input','data':{'texts':['nature']}}]}}
    return pair, result


def test_unjudged_topics_never_count_as_semantic_pass():
    pair, result = topic_fixture()
    checks, manual = assess(pair,'en',result,{'target_uids':[]},'nature','pinned',{},'qdrant-hybrid')
    assert all(checks.values())
    assert manual['topic_relevance']['status'] == 'pending'
    assert manual['actual_prose_language']['status'] == 'not_applicable_no_generated_prose'
    assert summary([{'checks':checks,'manual_review':manual}])['manual_review_pending'] == 1


def test_missing_or_mismatched_trace_data_and_visible_internal_ids_are_flagged():
    pair, result = topic_fixture()
    result['request_trace']['events'] = result['request_trace']['events'][:2]
    result['answer'] = 'Nature 【P1】'
    checks, _ = assess(pair,'en',result,{'target_uids':[]},'nature','pinned',{},'qdrant-hybrid')
    assert checks['trace_database_input'] is False
    assert checks['trace_embedding_input'] is False
    assert checks['no_visible_internal_citations'] is False
    assert checks['trace_answer_input'] is False
