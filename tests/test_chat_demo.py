"""The recorded demo gives the same job state shape as the real worker."""
import time

from ui.demo import DemoJobs, pick


def test_question_picks_the_matching_recorded_run():
    assert pick('Programmes from ARD with German audio')['route']['filters']['source'] == 'ard'
    assert pick('hej')['route'] == {'tool': 'llm_answer'}
    assert pick('something else')['question'].startswith('Find the programme Gottesgarten')


def test_replay_runs_through_the_trace_steps_and_finishes():
    jobs = DemoJobs(speed=1000)
    identifier = jobs.start('Find the programme Gottesgarten')
    time.sleep(0.03)
    state = jobs.get(identifier)
    assert state['status'] == 'complete'
    assert [step['status'] for step in state['steps']] == ['complete'] * len(state['steps'])
    ids = [event['id'] for event in state['request_trace']['events']]
    assert ids[:2] == ['original', 'applied-route'] and 'citations' in ids
    assert state['result']['programmes'][0]['cited']


def test_direct_answer_skips_the_search():
    jobs = DemoJobs(speed=1000)
    state = jobs.get(jobs.start('hi'))
    while state['status'] != 'complete':
        state = jobs.get(jobs.start('hi'))
    labels = [step['label'] for step in state['steps']]
    assert labels == ['Route query', 'Direct answer']
    assert jobs.get('unknown') is None
