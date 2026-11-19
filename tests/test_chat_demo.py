"""The recorded demo gives the same state as the real pipeline (ui/pipeline.py)."""
import time

from ui.demo import RUNS, DemoJobs, pick


def test_question_picks_the_recorded_run_with_the_most_words_in_common():
    assert pick('dream scenario')['question'].startswith('Find the film Dream Scenario')
    assert pick('hi, can you help me')['steps'][-1]['label'] == 'Direct answer'


def test_replay_shows_the_steps_one_by_one_and_finishes():
    jobs = DemoJobs(speed=1000)
    identifier = jobs.start('Dream Scenario')
    first = jobs.get(identifier)
    assert first['status'] == 'running' and first['steps'][-1]['seconds'] is None
    time.sleep(0.1)
    state = jobs.get(identifier)
    assert state['status'] == 'complete'
    # the title, not the uid: point numbers change when the database is built again
    assert state['result']['programmes'][0]['title'] == 'Dream Scenario'
    assert jobs.get('unknown') is None


def test_every_recording_has_a_question_steps_and_an_answer():
    for run in RUNS:
        assert run['question'] and run['steps'][0]['label'] == 'Route query' and run['result']['answer']
