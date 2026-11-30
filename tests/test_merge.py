"""Merging the broadcasters, and live questions phrased as 'on tv'."""

from models.router_rules import apply_scope
from retrieval.bm25 import fuse


class Trace:
    def __init__(self):
        self.data = {}

    def step(self, title):
        pass

    def add(self, **values):
        self.data.update(values)


def hit(uid, title, source):
    return (1.0, {"uid": uid, "title": title, "source": source})


def test_merge_similarity_is_observational_only():
    per_source = {
        "ARD": [hit("ARD:1", "Dream Scenario", "ard"), hit("ARD:2", "Rosenkrieg", "ard")],
        "3CAT": [hit("3CAT:1", "T2xC1", "3cat"), hit("3CAT:2", "T1xC3", "3cat")],
    }
    relevance = {"ARD:1": {"cosine": 0.57, "keyword": 1}, "ARD:2": {"cosine": 0.47, "keyword": None},
                 "3CAT:1": {"cosine": 0.39, "keyword": None}, "3CAT:2": {"cosine": 0.38, "keyword": None}}
    trace = Trace()
    entries = fuse(per_source, trace, query="dream scenario", relevance=relevance)
    reversed_relevance = {uid: {"cosine": 1 - values["cosine"]} for uid, values in relevance.items()}
    other = fuse(per_source, Trace(), query="dream scenario", relevance=reversed_relevance)
    assert [e["movie"]["uid"] for e in entries] == ["ARD:1", "3CAT:1", "3CAT:2", "ARD:2"]
    assert [e["movie"]["uid"] for e in entries] == [e["movie"]["uid"] for e in other]
    assert trace.data["merged"][0]["cosine"] == 0.57
    assert not any(e["movie"].get("weaker_match") for e in entries)
    assert not trace.data["below_relevance"]
    assert "merge_floor" not in trace.data


def test_merge_keeps_a_keyword_match_even_with_low_similarity():
    per_source = {"ARD": [hit("ARD:1", "A", "ard")], "3CAT": [hit("3CAT:1", "Especial Messi", "3cat")]}
    relevance = {"ARD:1": {"cosine": 0.60, "keyword": None}, "3CAT:1": {"cosine": 0.40, "keyword": 1}}
    entries = fuse(per_source, Trace(), query="messi", relevance=relevance)
    assert {e["movie"]["uid"] for e in entries} == {"ARD:1", "3CAT:1"}


def test_merge_without_search_words_keeps_the_rank_order():
    per_source = {"ARD": [hit("ARD:1", "A", "ard"), hit("ARD:2", "B", "ard")], "3CAT": [hit("3CAT:1", "C", "3cat")]}
    entries = fuse(per_source, Trace(), query="")
    assert [e["movie"]["uid"] for e in entries] == ["3CAT:1", "ARD:1", "ARD:2"]


def test_on_tv_tonight_searches_the_tv_guide():
    decision = {"tool": "search_db", "query": "messi", "filters": {}}
    apply_scope(decision, "i love the sport messi plays. is that on tv tonight?")
    assert decision["filters"]["live"] == "tonight"
    plain = {"tool": "search_db", "query": "night", "filters": {"live": "tonight"}}
    apply_scope(plain, "documentaries about the night")
    assert "live" not in plain["filters"]  # no time named: the proposal is not grounded


def test_at_channel_tonight_keeps_the_requested_channel():
    decision = {"tool": "search_db", "query": "", "filters": {}}
    apply_scope(decision, "what is live tonight at sx3?")
    assert decision["filters"] == {"channel": "SX3", "live": "tonight"}


def test_channel_name_is_detected_without_language_specific_preposition():
    from data.psm.live import channel_in_question

    assert channel_in_question("¿Qué hay esta noche en SX3?") == "SX3"
    assert channel_in_question("SX3 今晚有什么节目？") == "SX3"
    assert channel_in_question("one sport tonight") is None


def test_source_only_guide_search_keeps_broadcaster_scope():
    for question, channel in [
        ("jeg vil se noget fra ZDF kl. 12", None),
        ("what is on channel ZDF at 12:00?", "ZDF"),
        ("from ZDF, what is on ZDFinfo at 12:00?", "ZDFinfo"),
        ("what is on ZDF HD at 12:00?", "ZDF"),
    ]:
        decision = {"tool": "search_db", "query": "", "filters": {"source": "zdf", "live": "12:00"}}
        apply_scope(decision, question)
        expected = {"source": "zdf", "live": "12:00"}
        if channel:
            expected["channel"] = channel
        assert decision["filters"] == expected, question


def test_guide_timestamp_is_separate_from_a_programmes_release_year():
    question = "Find i tv-guiden fra ZDF udsendelsen på ZDFinfo kl. 2027-08-17T18:30 med engelske undertekster"
    expected = {"source": "zdf", "channel": "ZDFinfo", "live": "2027-08-17t18:30", "subtitle_language": "en"}
    for suffix, proposed, keep in [
        ("", "2027", False), ("", "1830", False),
        (" fra 2010 eller senere", "2010", True), (" fra 2027", "2027", True),
        (" udgivet sidste år", "2026", True),
    ]:
        decision = {"tool": "search_db", "query": "", "filters": {**expected, "releaseDate": proposed}}
        apply_scope(decision, question + suffix)
        assert decision["filters"] == (dict(expected, releaseDate=proposed) if keep else expected)
