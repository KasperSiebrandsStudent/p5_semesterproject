"""Reply language must reach every answer branch without becoming search filters."""
import json
import threading
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from eval.tracing import Trace
from models.response_language import LANGUAGES, response_prompt
from models.decision import DecisionModel
from models.query_builder import load_template
from orchestrator.graph import answer_query, build_graph
from orchestrator.nodes import Nodes
from retrieval.bm25 import BM25Search, write_answer
from retrieval.bm25_core import BM25
from ui.server import Handler


def test_selected_reply_language_overrides_question_language_and_preserves_identifiers():
    prompt = response_prompt("Answer in the language of the user's question.", 'da')
    assert "language of the user's question" not in prompt
    assert 'Danish (da)' in prompt and 'titles' in prompt and 'citation IDs' in prompt
    assert response_prompt('existing prompt', None) == 'existing prompt'
    with pytest.raises(ValueError): response_prompt('prompt', 'unsupported')


@pytest.mark.parametrize(('language', 'name'), [('da', 'Danish'), ('en', 'English'), ('de', 'German')])
def test_selected_language_reaches_direct_answer_but_not_router(monkeypatch, language, name):
    routed, calls = [], []
    class Router:
        def route(self, query, trace):
            routed.append(query)
            trace.step('Route query')
            return {'tool': 'llm_answer'}
    monkeypatch.setattr('orchestrator.nodes.generate_llm_answer', lambda **kw: calls.append(kw) or 'Hej!')
    graph = build_graph(None, Router())
    trace = answer_query(graph, 'Hello', response_language=language)
    assert trace.state['answer'] == 'Hej!' and routed == ['Hello']
    assert f'{name} ({language})' in calls[0]['system_prompt']
    assert calls[0]['response_language'] == language
    assert calls[0]['user_input'] == 'Hello'
    assert trace.record['steps'][0]['data']['response_language'] == language


def test_catalogue_answer_uses_requested_language_without_changing_query_or_context(monkeypatch):
    calls = []
    monkeypatch.setattr('retrieval.bm25.ask_llm', lambda **kw: calls.append(kw) or 'Her er filmen [ARD:1].')
    answer = write_answer('Find Dream Scenario', 'Original German catalogue text [ARD:1]', Trace('question'), response_language='da')
    assert '[ARD:1]' in answer
    assert 'Danish (da)' in calls[0]['system_prompt']
    assert '**Alle resultater**' in calls[0]['system_prompt']
    assert 'All results' not in calls[0]['system_prompt']
    assert calls[0]['user_input'] == 'Find Dream Scenario'
    assert calls[0]['db_output'] == 'Original German catalogue text [ARD:1]'
    assert calls[0]['response_language'] == 'da'


def test_no_results_are_localized_and_output_language_never_becomes_an_audio_filter(monkeypatch):
    calls = []
    monkeypatch.setattr('orchestrator.nodes.ask_llm', lambda **kw: calls.append(kw) or 'Jeg fandt ingen programmer.')
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template(); router.finetuned = True
    router._generate = lambda _: 'call:search_db{query:penguins,source:ard}'
    search = BM25Search.__new__(BM25Search)
    search.dense = False; search.indexes = {'ARD': BM25([])}
    trace = answer_query(build_graph(search, router), 'Find penguins on ARD', response_language='da')
    assert trace.state['answer'] == 'Jeg fandt ingen programmer.'
    assert trace.state['filters'] == {'source': 'ard'}
    assert 'Danish (da)' in calls[0]['system_prompt']
    assert 'couldn\'t find' in calls[0]['user_input']


def test_missing_live_listing_is_translated_without_losing_citation(monkeypatch):
    calls = []
    monkeypatch.setattr('orchestrator.nodes.ask_llm', lambda **kw: calls.append(kw) or 'Yderligere udsendelse: **News** [ARD:live-1]')
    state = {'trace': Trace('news'), 'answer': 'Her er nyhederne.', 'response_language': 'da',
             'entries': [{'movie': {'uid': 'ARD:live-1', 'title': 'News', 'live': True}}]}
    result = Nodes(None, None).verify_answer(state)
    assert '[ARD:live-1]' in result['answer']
    assert result['report']['invalid'] == []
    assert '[ARD:live-1]' in calls[0]['user_input']
    assert 'Danish (da)' in calls[0]['system_prompt']


@pytest.fixture
def api():
    calls = []
    jobs = SimpleNamespace(start=lambda *args, **kw: calls.append((args, kw)) or 'test-id')
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.jobs, server.demo = jobs, False
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    yield 'http://127.0.0.1:' + str(server.server_address[1]), calls
    server.shutdown(); server.server_close(); thread.join()


def post(url, body):
    req = Request(url + '/api/questions', data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=2) as response: return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def test_api_passes_valid_language_separately_from_viewer_country(api):
    url, calls = api
    status, _ = post(url, {'question': 'Hallo', 'viewer_country': 'DE', 'response_language': 'da'})
    assert status == 202
    assert calls[0][1]['response_language'] == 'da'
    assert calls[0][1]['viewer_country'] == 'DE'
    with urlopen(url + '/api/response-languages') as response:
        settings = json.load(response)
    assert settings['languages'] == LANGUAGES
    assert set(settings['languages']) == {'da', 'en', 'de'}
    with urlopen(url + '/i18n.js') as response:
        assert response.status == 200 and 'text/javascript' in response.headers['Content-Type']
    assert settings['country_languages']['DK'] == ['da']


@pytest.mark.parametrize('language', ['auto', 'unsupported', 'Danish', 'ca', 'fr', 12, [], {'code': 'da'}])
def test_api_rejects_invalid_language_before_starting_job(api, language):
    url, calls = api
    status, body = post(url, {'question': 'hello', 'response_language': language})
    assert status == 400 and 'language' in body['error'] and not calls


def test_api_keeps_older_clients_without_language_working(api):
    url, calls = api
    assert post(url, {'question': 'hello'})[0] == 202
    assert calls[0][1]['response_language'] is None


@pytest.mark.parametrize(('language', 'opening'), [('da', 'Svar kun på dansk.'), ('en', 'Reply only in English.'), ('de', 'Antworte ausschließlich auf Deutsch.')])
def test_language_reminder_follows_source_text_and_history_in_actual_model_payload(monkeypatch, language, opening):
    from models import llm
    captured = []
    def chat(**kwargs):
        captured.append(kwargs)
        return iter([{'message': {'content': 'Answer [ARD:31]'}, 'done': True,
                      'prompt_eval_count': 100, 'eval_count': 10}])
    monkeypatch.setattr(llm.client, 'chat', chat)
    history = [('Original question', 'Dieser Film handelt von Träumen [ARD:31].')]
    query = 'Find Dream Scenario'
    context = '[ARD:31] Dream Scenario\nBeschreibung: Ein Professor erscheint in fremden Träumen.'
    summary = 'Frühere Antworten waren auf Deutsch.'
    trace = Trace(query)
    trace.step('Write answer')
    with trace.capture():
        answer = llm.ask_llm(response_prompt('Use only the source facts.', language), query,
                             db_output=context, history=history, history_summary=summary,
                             response_language=language, trace=trace, quiet=True)
    request = captured[0]
    assert request['messages'][0]['content'].startswith(opening)
    assert request['messages'][1:3] == [{'role': 'user', 'content': history[0][0]}, {'role': 'assistant', 'content': history[0][1]}]
    user = request['messages'][-1]['content']
    assert user.startswith('User input:\n' + query)
    assert context in user and summary in user
    assert user.rfind(opening) > user.index(summary) > user.index(context)
    assert user.split('\n\n')[-1].startswith(opening)
    assert answer == 'Answer [ARD:31]'
    assert len(captured) == 1
    assert trace.record['operations'][0]['response_language'] == language
    assert trace.record['operations'][0]['input_tokens'] == 100


def test_omitted_language_keeps_model_payload_unchanged(monkeypatch):
    from models import llm
    requests = []
    monkeypatch.setattr(llm.client, 'chat', lambda **kwargs: requests.append(kwargs) or iter([{'message': {'content': 'Answer'}, 'done': True}]))
    assert llm.ask_llm('Existing system', 'Original query', db_output='Original context', quiet=True) == 'Answer'
    assert requests[0]['messages'] == [{'role': 'system', 'content': 'Existing system'},
                                      {'role': 'user', 'content': 'User input:\nOriginal query\n\nDatabase results:\nOriginal context'}]


def test_invalid_language_is_rejected_before_any_model_request(monkeypatch):
    from models import llm
    requests = []
    monkeypatch.setattr(llm.client, 'chat', lambda **kwargs: requests.append(kwargs))
    with pytest.raises(ValueError, match='Unsupported reply language'):
        llm.ask_llm('System', 'Question', response_language='auto', quiet=True)
    assert not requests
