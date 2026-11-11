"""
Query understanding on the PSM catalogue: the filters a search gets must be
the ones the request states, whatever the router model returned.

The router model is not called. Each test gives a fixed model output, so it
runs without the cluster:
    CATALOG_FORMAT=psm-jsonl python -m pytest tests/test_psm_rules.py
"""

import pytest

from data.catalogs import catalog_format

if catalog_format() != "psm-jsonl":
    pytest.skip("needs CATALOG_FORMAT=psm-jsonl", allow_module_level=True)

from eval.routing_cases import CASES
from models.decision import DecisionModel
from models.query_builder import load_template
from models.tool import LLM_ANSWER, SEARCH_DB


def make_router(model_output):
    """A DecisionModel that returns a fixed model output instead of calling Ollama."""
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router._generate = lambda query: model_output
    return router


SEARCH_CASES = [case for case in CASES if case["tool"] == SEARCH_DB]


@pytest.mark.parametrize("case", SEARCH_CASES, ids=[case["query"] for case in SEARCH_CASES])
def test_rules_find_the_filters_when_the_model_gives_none(case):
    # the model picks search_db but puts the whole request in query
    router = make_router(f"call:search_db{{query:<escape>{case['query']}<escape>}}")
    route = router.route(case["query"])
    assert route["tool"] == SEARCH_DB
    assert route["filters"] == case["filters"], route


def test_duration_words_leave_the_search_text():
    router = make_router("call:search_db{query:<escape>documentary sunsets under an hour<escape>}")
    route = router.route("a documentary about sunsets under an hour")
    assert route["filters"] == {"max_duration_minutes": "60"}
    assert "hour" not in route["query"], route


def test_filter_the_request_does_not_state_is_removed():
    # the model guesses the audio language from the language of the request
    router = make_router(
        "call:search_db{query:<escape>dokumentar natur<escape>, audio_language:<escape>da<escape>}"
    )
    route = router.route("jeg vil gerne se en dokumentar om natur")
    assert route["filters"] == {}, route


def test_unknown_category_goes_back_to_the_search_text():
    router = make_router(
        "call:search_db{query:<escape>sunsets<escape>, category:<escape>Documentary<escape>}"
    )
    route = router.route("a documentary about sunsets")
    assert route["filters"] == {}, route
    assert "Documentary" in route["query"], route


def test_category_named_in_the_request_stays_a_filter():
    router = make_router("call:search_db{query:<escape>natur<escape>, category:<escape>Dokus<escape>}")
    route = router.route("noget om natur i kategorien Dokus")
    assert route["filters"] == {"category": "Dokus"}, route


def test_model_value_is_corrected_from_the_request():
    # the model writes hours instead of minutes
    router = make_router(
        "call:search_db{query:<escape>historie<escape>, max_duration_minutes:<escape>1<escape>}"
    )
    route = router.route("noget om historie under en time")
    assert route["filters"] == {"max_duration_minutes": "60"}, route


def test_greeting_stays_a_direct_answer():
    router = make_router("call:llm_answer{}")
    assert router.route("hej") == {"tool": LLM_ANSWER}


def test_programme_word_overrides_a_wrong_direct_answer():
    router = make_router("call:llm_answer{}")
    route = router.route("vis programmer fra ARD med tysk tale")
    assert route["tool"] == SEARCH_DB
    assert route["filters"] == {"source": "ard", "audio_language": "de"}, route


# failures from the model smoke test on 11 November (docs/evaluations/JENKINS_RECOVERY_2026-11-11.md)

def test_source_fragment_is_corrected():
    router = make_router("call:search_db{query:<escape>Polonia<escape>, source:<escape>3<escape>}")
    route = router.route("Find the 3Cat programme Polonia")
    assert route == {"tool": SEARCH_DB, "query": "Polonia", "filters": {"source": "3cat"}}, route


def test_made_up_category_is_dropped():
    router = make_router("call:search_db{query:<escape>cooking<escape>, category:<escape>Catalan<escape>}")
    route = router.route("Find 3Cat programmes about cooking")
    assert route == {"tool": SEARCH_DB, "query": "cooking", "filters": {"source": "3cat"}}, route


def test_number_left_from_source_name_leaves_the_search_text():
    router = make_router("call:search_db{query:<escape>3<escape>, audio_language:<escape>ca<escape>}")
    route = router.route("Find 3Cat programmes with Catalan audio")
    assert route["query"] == "", route
    assert route["filters"] == {"audio_language": "ca", "source": "3cat"}, route


def test_live_is_only_searched_when_the_request_says_live():
    router = make_router("call:search_db{query:<escape>nyheder<escape>}")
    route = router.route("vis ARD live kanaler med nyheder")
    assert route["filters"] == {"source": "ard", "content_scope": "live", "live_kind": "channel"}, route
    route = router.route("vis ARD programmer med nyheder")
    assert "content_scope" not in route["filters"], route


def test_route_is_accepted_by_the_search_contract():
    from retrieval.catalogue_search import CatalogueSearch

    class Vod:
        def search(self, conditions, limit):
            self.conditions = {spec.tag: value for spec, value in conditions}
            return {}

    router = make_router("call:search_db{query:<escape>historie<escape>}")
    route = router.route("ARD programmer om historie under 30 minutter med tyske undertekster")
    vod = Vod()
    CatalogueSearch(vod=vod).search(router.build_filled(route["query"], route["filters"]))
    assert vod.conditions == {"query": "historie", "source": "ard",
                              "max_duration_minutes": "30.0", "subtitle_language": "de"}

@pytest.mark.parametrize('code', ['ca', 'de', 'en', 'da', 'es'])
@pytest.mark.parametrize('word,key', [('audio','audio_language'), ('subtitles','subtitle_language')])
def test_explicit_iso_language_codes(code, word, key):
    router = make_router('call:search_db{query:<escape>programmes from<escape>}')
    route = router.route(f'Find programmes from ard with {code} {word}.')
    assert route['filters'] == {'source': 'ard', key: code}
    assert route['query'] == ''

@pytest.mark.parametrize('source', ['3cat', 'ard'])
def test_pure_duration_request_has_no_lexical_query(source):
    text = f'Find programmes from {source} under 30 minutes.'
    router = make_router(f'call:search_db{{query:<escape>{text}<escape>}}')
    route = router.route(text)
    assert route['query'] == ''
    assert route['filters'] == {'source': source, 'max_duration_minutes': '30'}

@pytest.mark.parametrize('topic', ['nature', 'programmes from space', 'de'])
def test_substantive_topics_are_preserved(topic):
    router = make_router(f'call:search_db{{query:<escape>{topic}<escape>}}')
    route = router.route(f'Find programmes from ard about {topic} under 30 minutes.')
    assert route['query'] == topic
    assert 'audio_language' not in route['filters']

def test_quoted_scaffolding_title_is_preserved():
    router = make_router('call:search_db{query:<escape>Programmes From<escape>}')
    assert router.route('Find the programme titled "Programmes From" from ard')['query'] == 'Programmes From'
