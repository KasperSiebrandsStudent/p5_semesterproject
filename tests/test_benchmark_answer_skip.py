"""Pipelines scored on routing and search only stop before the answer model.

The experiments marked answer: false in config/eval.yaml (dm1, dm3, rt1, rt2, rt4)
must still give every routing and search score, give no answer scores (None, not 0),
count no missing answer as an error, and keep the history of a chat as in the chat.
"""

from eval.benchmark import grading, setups, summary, suite
from tests.test_benchmark import case


def pipeline(monkeypatch):
    """The real graph with stand-in models; counts how often each answer model ran."""
    from models.decision import DecisionModel
    from models.query_builder import load_template
    from retrieval.bm25 import BM25Search
    from retrieval.bm25_core import BM25
    from tests.test_executions import FILM, LONG_FILM, FixtureDenseIndex

    router = DecisionModel.__new__(DecisionModel)
    router.finetuned = True
    router.template = load_template()
    router._generate = lambda query: ("call:llm_answer{}" if query.startswith("why")
                                      else "call:search_db{query:film,max_duration_minutes:30}")
    calls = {"write": 0, "direct": 0, "history": None}

    def write_answer(query, context, trace, **kwargs):
        calls["write"] += 1
        trace.step("Write answer")
        return "Here is Test film [ARD:1]."

    def direct(**kwargs):
        calls["direct"] += 1
        return "Number 1 was #1 in the meaning search."

    def follow_up(**kwargs):
        calls["history"] = kwargs.get("history")
        return kwargs["user_input"]

    monkeypatch.setattr("orchestrator.nodes.write_answer", write_answer)
    monkeypatch.setattr("orchestrator.nodes.generate_llm_answer", direct)
    monkeypatch.setattr("orchestrator.nodes.ask_llm", follow_up)
    monkeypatch.setattr("retrieval.bm25.score_answer", lambda *_, **__: [])
    monkeypatch.setattr("models.llm.ensure_model", lambda: None)
    search = BM25Search.__new__(BM25Search)
    search.dense = True
    search.indexes = {"ARD": BM25([FILM, LONG_FILM])}
    search.dense_indexes = {"ARD": FixtureDenseIndex()}

    class Routers:
        def get(self, name, think=None):
            return router

    return search, Routers(), calls


def cases_of(*rows):
    for row in rows:
        row.update(language="en", category=None, human_label=None, failure_category=None, notes=None)
    return list(rows)


def search_case(**overrides):
    return case(**{"id": "first", "question": "a film under 30 minutes", "conversation": None, "expected_tool": "search_db",
                   "expected_query": "film", "expected_filters": {"max_duration_minutes": "30"},
                   "expected_titles": {"Test film": 3}, "answer_must_contain": ["Test film"], **overrides})


def test_a_search_without_answer_keeps_every_routing_and_search_score(monkeypatch):
    from eval.benchmark.__main__ import run_all
    search, routers, calls = pipeline(monkeypatch)
    variant = dict(setups.variants(["default"])[0], answer=False)

    (run,) = run_all(cases_of(search_case()), [variant], search, routers, 1, lambda first, second: None)

    assert calls["write"] == 0  # the answer model never ran
    assert run["error"] is None and run["answer_skipped"] is True and run["answer"] is None
    # routing and search: all there
    assert run["tool_ok"] and run["query_exact"] and run["filters_exact"] and run["path"] == "search"
    assert run["found_recall"] == 1.0 and run["found_first_rank"] == 1 and run["ranking_ndcg"] is not None
    assert run["requirements_share"] is not None and run["found"] and run["context"]
    assert run["route_seconds"] is not None and run["search_seconds"] is not None and run["searches"] == 2
    # the answer's scores are not measured, not zero
    for key in ("must_contain", "citations_valid", "reply_language_ok", "titles_shown",
                "question_answer_similarity", "answer_programmes_similarity", "no_results_ok"):
        assert run[key] is None, key
    assert run["query_to_answer_seconds"] is None and run["answer_ttft_seconds"] is None


def test_a_turn_a_follow_up_builds_on_is_still_answered(monkeypatch):
    from eval.benchmark.__main__ import run_all
    search, routers, calls = pipeline(monkeypatch)
    chat = cases_of(search_case(conversation="c"),
                    case(id="why", question="why is number 1 first?", conversation="c",
                         expected_tool="llm_answer", expected_filters={}))
    variant = dict(setups.variants(["default"])[0], answer=False)

    first, why = run_all(chat, [variant], search, routers, 1, lambda first, second: None)

    assert calls["write"] == 1 and calls["direct"] == 0  # turn 1 answered, the last turn not
    assert first["answer_skipped"] is False and first["must_contain"] == 1.0
    assert "1. Test film" in calls["history"][0][1]  # the follow-up saw the same history as in the chat
    assert why["answer_skipped"] is True and why["error"] is None
    assert why["tool_ok"] and why["path"] == "direct_answer" and why["explanation_grounded"] is None


def test_a_pipeline_with_answers_is_unchanged(monkeypatch):
    from eval.benchmark.__main__ import run_all
    search, routers, calls = pipeline(monkeypatch)
    variant = setups.variants(["default"])[0]  # no "answer" key: answers, as before

    (run,) = run_all(cases_of(search_case()), [variant], search, routers, 1, lambda first, second: None)

    assert calls["write"] == 1 and run["answer_skipped"] is False
    assert run["must_contain"] == 1.0 and run["titles_shown"] == 1.0 and run["query_to_answer_seconds"] is not None


def test_the_suite_skips_answers_only_where_no_experiment_needs_them():
    planned = suite.plan()
    answers = {variant["name"]: variant["answer"] for variant in planned["variants"]}
    needs = {tag for tag, options in suite.SUITE["experiments"].items()
             if (options or {}).get("answer", True) and tag in planned["experiments"]}
    # every pipeline of an experiment with answers answers
    for tag in needs:
        assert all(answers[name] for name in planned["experiments"][tag]), tag
    # and only the routing/search experiments' own pipelines do not
    assert not answers["base_router"] and not answers["default|bm25"] and not answers["default|no-bm25:title"]
    assert answers["default"] and answers["fg_gemma"] and answers["gpt_oss"]
    # alone, dm1 needs no answer at all
    alone = suite.plan(selected=["dm1"])
    assert not any(variant["answer"] for variant in alone["variants"])


def test_the_experiments_without_answers_name_no_answer_metric():
    from eval.benchmark.experiments import EXPERIMENTS
    answer_metrics = {"citations_valid", "answer_programmes_similarity", "question_answer_similarity",
                      "must_contain", "expected_answer_similarity", "reply_language_ok", "no_results_ok",
                      "explanation_grounded", "answer_ttft_seconds", "answer_seconds", "first_token_seconds",
                      "query_to_answer_seconds", "titles_shown"}
    for tag, options in suite.SUITE["experiments"].items():
        if (options or {}).get("answer", True) is False:
            assert not answer_metrics & set(EXPERIMENTS[tag]["metrics"]), tag


def test_times_are_compared_only_between_runs_that_both_answered():
    runs = [{"variant": "a", "id": "q", "repeat": 1, "total_seconds": 30.0, "found_ndcg": 1.0, "answer_skipped": False},
            {"variant": "b", "id": "q", "repeat": 1, "total_seconds": 1.0, "found_ndcg": 0.5, "answer_skipped": True}]
    (row,) = summary.compare(runs)
    assert row["total_seconds_difference"] is None
    assert row["found_ndcg_difference"] == -0.5
    rows = summary.summarize(runs, samples=10)
    assert next(r for r in rows if r["variant"] == "b" and r["by"] == "all")["answers_skipped"] == 1


def test_programmes_found_without_an_answer_go_into_the_pool():
    results = {"runs": [{"variant": "default|bm25", "id": "q", "repeat": 1, "turn": 1, "question": "?",
                         "answer": None, "answer_skipped": True, "context": None,
                         "found": [{"uid": "ARD:1", "title": "Test film"}]}]}
    assert "ARD:1" in grading.pools(results)["q"]["programmes"]
