"""Failures must remain visible, with the same trace, without silent retries."""
import pytest
from models import llm
from models.decision import DecisionModel
from models.output_errors import ModelOutputError
from models.query_builder import load_template
from eval.tracing import Trace
from eval.benchmark.run import observe
from eval.benchmark.scores import score_route
from orchestrator.graph import build_graph


def trace_for(question='Question'):
    trace=Trace(question)
    trace.step('Write answer')
    return trace


@pytest.mark.parametrize('reason', ['stop', 'length'])
def test_thinking_only_completion_is_an_error_not_an_answer(monkeypatch, reason):
    calls=[]
    def chat(**kwargs):
        calls.append(kwargs)
        return iter([{'message': {'thinking': 'private reasoning', 'content': ''}, 'done': False},
                     {'message': {'content': ''}, 'done': True, 'done_reason': reason,
                      'eval_count': 7, 'prompt_eval_count': 9}])
    monkeypatch.setattr(llm.client,'chat',chat)
    trace=trace_for()
    with trace.capture(), pytest.raises(ModelOutputError) as caught:
        llm.ask_llm('System','Question',quiet=True,trace=trace)
    assert caught.value.code=='empty_model_response'
    assert len(calls)==1
    event=trace.record['operations'][0]
    assert event['status']=='failed' and event['done_reason']==reason
    assert event['thinking_chars']==len('private reasoning') and event['content_chars']==0
    assert event['output_tokens']==7
    assert 'private reasoning' not in str(trace.record)


def test_partial_stream_without_completion_is_not_success(monkeypatch):
    monkeypatch.setattr(llm.client,'chat',lambda **kw: iter([{'message': {'content':'Partial'}}]))
    trace=trace_for()
    with trace.capture(), pytest.raises(ModelOutputError) as caught:
        llm.ask_llm('System','Question',quiet=True,trace=trace)
    assert caught.value.code=='incomplete_model_stream'
    assert trace.record['streamed_answer']=='Partial'
    assert trace.record['operations'][0]['status']=='failed'


def test_normal_stream_keeps_answer_and_parameters(monkeypatch):
    calls=[]
    def chat(**kwargs):
        calls.append(kwargs)
        return iter([{'message': {'thinking': 'reason', 'content':None}},
                     {'message': {'content':'A real answer.'},'done':True,'done_reason':'stop'}])
    monkeypatch.setattr(llm.client,'chat',chat)
    trace=trace_for()
    with trace.capture():
        assert llm.ask_llm('System','Question',quiet=True,trace=trace)=='A real answer.'
    assert calls[0]['think'] is False
    assert calls[0]['options']==llm.LLM_CONFIG['request']
    assert trace.record['operations'][0]['status']=='complete'


def invalid_router():
    router=DecisionModel.__new__(DecisionModel)
    router.model='test-base'
    router.template=load_template()
    router.finetuned=True
    router._generate=lambda query:''
    return router


def test_parallel_routes_keep_their_own_response_metadata(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from types import SimpleNamespace

    monkeypatch.setattr(llm.client, 'list', lambda: {'models': [{'model': 'test-router'}]})

    def chat(messages, **kwargs):
        tokens = int(messages[-1]['content'])
        return SimpleNamespace(message=SimpleNamespace(content='call:llm_answer{}', tool_calls=[]),
                               eval_count=tokens, done_reason='stop', prompt_eval_duration=1_000_000,
                               eval_duration=tokens * 1_000_000)

    monkeypatch.setattr(llm.client, 'chat', chat)
    router = DecisionModel(model='test-router')
    generate = router._generate
    responses_ready = Barrier(2)

    def generate_together(query):
        raw = generate(query)
        responses_ready.wait(timeout=5)
        return raw

    monkeypatch.setattr(router, '_generate', generate_together)

    def route(query):
        trace = Trace(query)
        assert router.route(query, trace)['tool'] == 'llm_answer'
        data = trace.record['steps'][0]['data']
        return data['router_response']['output_tokens'], router.last_timing['generate_seconds']

    with ThreadPoolExecutor(2) as executor:
        assert list(executor.map(route, ['5', '10'])) == [(5, 0.005), (10, 0.01)]


def test_invalid_router_output_does_not_fall_through_to_direct_answer(monkeypatch):
    calls=[]
    monkeypatch.setattr('orchestrator.nodes.generate_llm_answer',lambda **kw:calls.append(kw))
    graph=build_graph(None,invalid_router())
    observation,history=observe(graph,'Find Dream Scenario on ARD.',[], 'en')
    assert calls==[] and history is None
    assert observation['path']=='routing_error'
    assert observation['error_code']=='invalid_router_output'
    assert observation['router_raw']=='' and observation['router_parsed'] is False
    assert observation['timing']['total_seconds']>=0
    # Even a direct-answer gold case must not receive credit for invalid parsing.
    case={'expected_tool':'llm_answer','expected_query':None,'expected_filters':None}
    assert score_route(case,observation)['tool_ok'] is False


def test_answer_failure_keeps_route_and_prior_state(monkeypatch):
    class Router:
        def route(self,query,trace):
            trace.step('Route query')
            trace.add(router_raw='call:llm_answer{}', parsed=True)
            return {'tool':'llm_answer'}
    def blank(**kw):
        raise ModelOutputError('empty_model_response','test-answer','No visible answer.',done_reason='stop')
    monkeypatch.setattr('orchestrator.nodes.generate_llm_answer',blank)
    observation,history=observe(build_graph(None,Router()),'Explain episode numbers.',[], 'en')
    assert history is None
    assert observation['route']['tool']=='llm_answer'
    assert observation['router_parsed'] is True
    assert observation['error_code']=='empty_model_response'
    assert observation['error_details']['done_reason']=='stop'
    assert observation['timing']['route_seconds'] is not None and observation['timing']['total_seconds']>=0
    assert observation['answer']==''


def test_failed_search_answer_preserves_retrieved_source_evidence(monkeypatch):
    film={'uid':'ard:31','source':'ard','title':'Dream Scenario','description':'A professor appears in dreams.'}
    class Graph:
        def invoke(self,state):
            trace=state['trace']
            trace.step('Route query')
            trace.add(router_raw='call:search_db{title:Dream Scenario}', parsed=True)
            trace.state={**state,'route':{'tool':'search_db','query':'','filters':{'title':'Dream Scenario'}},
                         'entries':[{'movie':film}], 'context':'Source evidence: professor appears in dreams.'}
            trace.step('Write answer')
            raise ModelOutputError('empty_model_response','test-model','No text.')
    monkeypatch.setattr('ui.pipeline.result',lambda *args:{'metrics':{},'programmes':[]})
    observation,history=observe(Graph(),'Find Dream Scenario.',[], 'en')
    assert history is None and observation['path']=='search'
    assert observation['found'][0]['uid']=='ard:31'
    assert observation['evidence']=='Source evidence: professor appears in dreams.'
    assert observation['router_parsed'] is True
    assert observation['error_code']=='empty_model_response'


def test_ui_marks_bad_router_as_failed_without_calling_answer_model(monkeypatch):
    import threading
    from ui.pipeline import Jobs
    trace=Trace('Find Dream Scenario')
    jobs=Jobs.__new__(Jobs)
    jobs.models = {}
    jobs.graph=build_graph(None,invalid_router())
    jobs.jobs={'test':{'trace':trace,'history':[],'history_summary':'','state':None,'error':None}}
    jobs.busy=threading.Lock()
    jobs.busy.acquire()
    monkeypatch.setattr('ui.pipeline.save_execution',lambda *args:None)
    jobs.run('test')
    result=jobs.get('test')
    assert result['status']=='error'
    assert any(step['data'].get('error_code')=='invalid_router_output' for step in result['steps'])
    assert not jobs.busy.locked()


def test_invalid_warmup_output_does_not_abort_the_suite(monkeypatch):
    from models import decision
    from eval.benchmark import setups
    warmed=[]
    class Router:
        def __init__(self,**kwargs):
            self.model=kwargs['model']
        def _generate(self,query):
            warmed.append(query)
            return ''
        def route(self,query):
            raise AssertionError('Warmup must not validate a scored route')
    monkeypatch.setattr(decision,'DecisionModel',Router)
    router=setups.Routers().get('functiongemma_base')
    assert router.model and warmed==['hi']
