"""Inclusive running-time requirements are distinct from programme-guide times."""
from copy import deepcopy
import pytest
from eval.tracing import Trace
from models.decision import DecisionModel
from models.query_builder import load_template, matches
from models.router_rules import apply_duration_requirement


def model(raw):
    router = DecisionModel.__new__(DecisionModel)
    router.finetuned = True
    router.template = load_template()
    router._generate = lambda _: raw
    return router


@pytest.mark.parametrize(('question','raw'), [
 ('Find 3Cat-programmer på højst en time.', 'call:search_db{channel:3Cat,live:now,query:programmer}'),
 ('Find 3Cat programmes lasting at most one hour.', 'call:search_db{max_duration_minutes:3,source:3cat}'),
])
def test_known_bilingual_failure_and_trace(question, raw):
    trace=Trace(question)
    route=model(raw).route(question,trace)
    assert route['filters']=={'source':'3cat','max_duration_minutes':'60'}
    assert trace.record['steps'][0]['data']['duration_corrections']
    assert trace.record['steps'][0]['data']['overridden']


@pytest.mark.parametrize(('phrase','minutes'), [
 ('at most one hour',60),('højst én time',60),('at most 2 hours',120),
 ('no longer than 45 minutes',45),('no more than 90 minutes',90),
 ('maksimalt 30 minutter',30),('up to 1.5 hours',90),('højst 1,5 timer',90),
 ('at most half an hour',30),('højst en halv time',30),
 ('maximum of 60 minutes',60),('højst et minut',1),('max. 20 min',20),('at most 0.5 hours',30),
])
def test_explicit_inclusive_single_unit_bounds(phrase, minutes):
    route={'tool':'search_db','query':'wildlife','filters':{'audio_language':'de'}}
    apply_duration_requirement(route,'Find programmes '+phrase+'.')
    assert route['filters']=={'audio_language':'de','max_duration_minutes':str(minutes)}
    assert route['query']=='wildlife'


@pytest.mark.parametrize('question',[
 'Find programmes.', 'Find programmes from 2000.', 'What is on ARD at 20:00?',
 'Find programmes about one hour of history.', 'Find programmes under one hour.',
 'Find programmes lasting more than one hour.', 'Find programmes at most 0 minutes.',
 'Find programmes at most 11 hours.', 'Find programmes at most 1.001 hours.',
 'Find programmes at most one hour and 30 minutes.',
 'Find programmes at most 1 hour 30 minutes.',
 'Find programmes at most one hour thirty minutes.',
 'Find programmes at most '+ '9'*1000 +' hours.',
 'Find programmes at most one hour or two hours.',
 'Find programmes at most 30 minutes or at most 60 minutes.',
 'Find programmes preferably at most one hour.',
 'I do not want programmes at most one hour.',
 'Find the film "At Most One Hour".',
 'Does Dream Scenario last at most one hour?',
 'Hvor lang er filmen, højst en time?',
])
def test_unsupported_or_nonfilter_requests_do_not_get_new_constraints(question):
    route={'tool':'search_db','query':'unchanged','filters':{}}
    before=deepcopy(route)
    assert apply_duration_requirement(route,question)==[]
    assert route==before


@pytest.mark.parametrize('when',['tonight','tomorrow at 20:00','live','on TV3'])
def test_explicit_live_scope_is_kept(when):
    route={'tool':'search_db','query':'','filters':{'live':'now'}}
    apply_duration_requirement(route,'Find programmes '+when+' lasting at most one hour.')
    assert route['filters']=={'live':'now','max_duration_minutes':'60'}


def test_existing_subtitle_audio_and_duration_boundaries_survive():
    router=model('call:search_db{source:3cat,audio_language:ca,live:now}')
    route=router.route('Find 3Cat programmes with Catalan audio and English subtitles lasting at most one hour.')
    assert route['filters']=={'source':'3cat','audio_language':'ca','subtitle_language':'en','max_duration_minutes':'60'}
    filled=router.build_filled('',route['filters'])
    record={'source':'3cat','audio_languages':['ca'],'subtitle_languages':['en'],'duration':3600}
    assert all(matches(record,spec,value) for spec,value in filled)
    assert not all(matches(dict(record,duration=3601),spec,value) for spec,value in filled)


def test_corrections_survive_execution_history(monkeypatch,tmp_path):
    from eval import executions
    from ui.pipeline import steps
    question='Find 3Cat programmes lasting at most one hour.'
    trace=Trace(question)
    model('call:search_db{source:3cat,max_duration_minutes:3}').route(question,trace)
    trace.finish()
    snapshot=executions.snapshot(question,steps(trace.record,fields=executions.STEP_FIELDS),'complete',1)
    monkeypatch.setattr(executions,'DATABASE',tmp_path/'history.sqlite3')
    executions.save_execution('duration',snapshot)
    stored=executions.load_execution('duration')
    assert stored['stages'][0]['steps'][0]['data']['duration_corrections'][0]['after']=='60'
