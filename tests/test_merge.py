"""Merging the broadcasters, searching again, and live questions phrased as 'on tv'."""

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


def test_merge_leaves_out_programmes_far_below_the_best_match():
    per_source = {
        "ARD": [hit("ARD:1", "Dream Scenario", "ard"), hit("ARD:2", "Rosenkrieg", "ard")],
        "3CAT": [hit("3CAT:1", "T2xC1", "3cat"), hit("3CAT:2", "T1xC3", "3cat")],
    }
    relevance = {"ARD:1": {"cosine": 0.57, "keyword": 1}, "ARD:2": {"cosine": 0.47, "keyword": None},
                 "3CAT:1": {"cosine": 0.39, "keyword": None}, "3CAT:2": {"cosine": 0.38, "keyword": None}}
    trace = Trace()
    entries = fuse(per_source, trace, query="dream scenario", relevance=relevance)
    assert [e["movie"]["uid"] for e in entries] == ["ARD:1", "ARD:2"]
    assert {r["uid"] for r in trace.data["below_relevance"]} == {"3CAT:1", "3CAT:2"}
    assert trace.data["merge_floor"]["floor"] == 0.45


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


def test_search_again_replaces_every_search_word_and_recomputes_the_mode(monkeypatch):
    from orchestrator import nodes

    monkeypatch.setattr(nodes, "ask_llm", lambda **kwargs: " ".join(f"w{i}" for i in range(20)))
    state = {"trace": Trace(), "entries": [], "searched": ["Tatort"], "resolved_query": "Tatort tonight",
             "attempt": 1, "keywords": "", "route": {"tool": "search_db", "query": "", "mode": "title",
             "programme_title": "Tatort", "filters": {"title": "Tatort", "live": "tonight"}},
             "filters": {"title": "Tatort", "live": "tonight"}}
    update = nodes.Nodes(None, None).search_again(state)
    assert update["filters"] == {"live": "tonight"}            # the old title is gone, the time stays
    assert "programme_title" not in update["route"]
    assert len(update["keywords"].split()) == nodes.MAX_SEARCH_WORDS
    assert update["route"]["mode"] == "live"                   # recomputed, not the old "title"
