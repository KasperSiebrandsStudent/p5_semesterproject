import copy
import json
import pytest

from data.presentation import title_parts
from eval.tracing import Trace
from retrieval.bm25 import format_for_llm, verify


@pytest.mark.parametrize('separator',[' - ',' – ',' — ','-'])
def test_3cat_episode_prefix_is_separate_presentation_metadata(separator):
    row={'uid':'stable:123','source_psm':'3cat','title':'T1xC12'+separator+'De pel·lícula'}
    original=copy.deepcopy(row)
    parts=title_parts(row)
    assert parts=={'title':'De pel·lícula','original_title':row['title'],'episode_code':'T1xC12'}
    assert row==original


@pytest.mark.parametrize('provider,title',[
    ('ard','T1xC12 - De pel·lícula'),('3cat','T1xC12'),('3cat','1917'),
    ('3cat','De pel·lícula'),('3cat','T1xC12 - '),('3cat',None)])
def test_unrelated_and_missing_titles_are_not_guessed(provider,title):
    assert title_parts({'source_psm':provider,'title':title})['title']==title


def test_model_receives_clean_title_while_citations_check_both_aliases():
    movie={'uid':'3cat:stable','source_psm':'3cat','title':'T1xC12 - De pel·lícula'}
    entries=[{'movie':movie}]
    context=format_for_llm(entries)
    data=json.loads(context.split('] ',1)[1])
    assert data['title']=='De pel·lícula'
    assert 'T1xC12' not in context
    assert movie['title']=='T1xC12 - De pel·lícula'
    assert verify('De pel·lícula [3cat:stable]',entries,Trace('test'))=={'cited':['3cat:stable'],'invalid':[],'uncited':[]}
    assert verify('De pel·lícula',entries,Trace('test'))['uncited']==['De pel·lícula']
    assert verify('T1xC12 - De pel·lícula [3cat:stable]',entries,Trace('test'))['uncited']==[]
    assert verify('De pel·lícula [3cat:wrong]',entries,Trace('test'))['invalid']==['3cat:wrong']
