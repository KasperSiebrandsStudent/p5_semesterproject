"""The CSV benchmark (eval/benchmark.py): reading the cases and scoring a run, without the models."""
import pytest

from eval.benchmark import (DEFAULT_CASES, conversations, parse_filters, read_cases, score_answer_text,
                            score_route, score_titles, summarize, timing)


def write(tmp_path, text):
    path = tmp_path / "cases.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_example_csv_is_valid():
    cases = read_cases(DEFAULT_CASES)
    assert len(cases) >= 10
    assert {case["expected_tool"] for case in cases} == {"search_db", "llm_answer"}
    chat = next(chat for chat in conversations(cases) if len(chat) > 1)
    assert [case["id"] for case in chat] == ["chat1_search", "chat1_why", "chat1_refine"]


def test_filters_are_field_value_pairs_none_or_unchecked():
    assert parse_filters("source=ard; max_duration_minutes=30") == {"source": "ard", "max_duration_minutes": "30"}
    assert parse_filters("none") == {}
    assert parse_filters("") is None
    with pytest.raises(ValueError):
        parse_filters("source ard")


def test_a_bad_row_fails_before_the_models_load(tmp_path):
    with pytest.raises(ValueError, match="expected_tool"):
        read_cases(write(tmp_path, "question,expected_tool\nhi,search\n"))
    with pytest.raises(ValueError, match="unknown columns"):
        read_cases(write(tmp_path, "question,expected_tol\nhi,llm_answer\n"))
    cases = read_cases(write(tmp_path, "question,expected_titles\nhi,A | B\n,\n"))
    assert cases == [dict(cases[0], id="line2", expected_titles=["A", "B"])]


def test_route_scores_tool_words_and_each_filter():
    case = {"expected_tool": "search_db", "expected_query": "crime Usedom",
            "expected_filters": {"source": "ard", "max_duration_minutes": "30"}}
    route = {"tool": "search_db", "query": "usedom crime film",
             "filters": {"source": "ARD", "max_duration_minutes": 30, "audio_language": "de", "live": None}}
    scores = score_route(case, route)
    assert scores["tool_ok"] and not scores["query_exact"] and scores["query_f1"] == 0.8
    assert not scores["filters_exact"] and scores["filters_recall"] == 1.0 and scores["filters_precision"] == 2 / 3
    assert scores["filters_extra"] == ["audio_language=de"] and scores["filters_missing"] == []

    unchecked = score_route({"expected_tool": None, "expected_query": None, "expected_filters": None},
                            {"tool": "llm_answer"})
    assert unchecked["tool_ok"] is None and unchecked["filters_f1"] is None
    none_wanted = score_route({"expected_tool": "llm_answer", "expected_query": None, "expected_filters": {}},
                              {"tool": "llm_answer", "filters": {}})
    assert none_wanted["tool_ok"] and none_wanted["filters_exact"]


def test_titles_are_found_by_part_of_the_title_and_ranked():
    case = {"expected_titles": ["Usedom-Krimi", "Tatort"]}
    scores = score_titles(case, found=["Nikita", "Mörder unter uns – Der Usedom-Krimi"], shown=["Nikita"])
    assert scores == {"titles_found": 0.5, "titles_shown": 0.0, "first_title_rank": 2, "titles_missing": ["Tatort"]}


def test_answer_must_contain_and_timing_from_the_trace():
    case = {"answer_must_contain": ["Usedom", "FSK12"]}
    assert score_answer_text(case, "A crime film on usedom.")["must_contain"] == 0.5
    record = {"timing": {"total_seconds": 9.0, "marks": {"llm_called": 3.0, "llm_start_writing": 4.5},
                         "steps": [{"title": "Route query", "seconds": 0.2}, {"title": "Write answer", "seconds": 5.0}]}}
    assert timing(record)["route_seconds"] == 0.2 and timing(record)["llm_wait_seconds"] == 1.5
    assert timing(record)["first_token_seconds"] == 4.5 and timing(record)["answer_seconds"] == 5.0


def test_summary_per_router_and_language_skips_unchecked_scores():
    runs = [{"router": "decision_model", "language": "da", "expected_tool": "search_db", "error": None,
             "tool_ok": True, "filters_f1": None, "total_seconds": 2.0},
            {"router": "decision_model", "language": "en", "expected_tool": "search_db", "error": None,
             "tool_ok": False, "filters_f1": 0.5, "total_seconds": 4.0}]
    rows = {(row["by"], row["value"]): row for row in summarize(runs)}
    everything = rows[("all", "all")]
    assert everything["tool_ok"] == 0.5 and everything["filters_f1"] == 0.5 and everything["filters_f1_n"] == 1
    assert everything["total_seconds"]["median"] == 3.0 and everything["total_seconds"]["max"] == 4.0
    assert rows[("language", "da")]["tool_ok"] == 1.0


def test_a_chat_runs_through_the_graph_and_the_next_turn_gets_the_search_details(monkeypatch):
    from eval.benchmark import run_case
    from models.decision import DecisionModel
    from models.query_builder import load_template
    from orchestrator.graph import build_graph
    from retrieval.bm25 import BM25Search
    from retrieval.bm25_core import BM25
    from tests.test_executions import FILM, LONG_FILM, FixtureDenseIndex

    router = DecisionModel.__new__(DecisionModel)
    router.finetuned = True
    router.template = load_template()
    router._generate = lambda query: ("call:llm_answer{}" if query.startswith("why")
                                      else "call:search_db{query:film,max_duration_minutes:30}")
    seen = {}

    def write_answer(query, context, trace, **kwargs):
        trace.step("Write answer")
        return "Here is Test film [ARD:1]."

    def direct(**kwargs):
        seen["history"] = kwargs["history"]
        return "It was first in the meaning search."

    monkeypatch.setattr("orchestrator.nodes.write_answer", write_answer)
    monkeypatch.setattr("orchestrator.nodes.generate_llm_answer", direct)
    monkeypatch.setattr("orchestrator.nodes.ask_llm", lambda **kwargs: kwargs["user_input"])  # follow-up unchanged
    monkeypatch.setattr("retrieval.bm25.score_answer", lambda *_, **__: [])
    search = BM25Search.__new__(BM25Search)
    search.dense = True
    search.indexes = {"ARD": BM25([FILM, LONG_FILM])}
    search.dense_indexes = {"ARD": FixtureDenseIndex()}
    graph = build_graph(search, router)

    first = {"question": "a film under 30 minutes", "expected_tool": "search_db", "expected_query": "film",
             "expected_filters": {"max_duration_minutes": "30"}, "expected_titles": ["Test film"],
             "expected_answer": None, "answer_must_contain": ["Test film"]}
    run, turn = run_case(graph, first, [], encoder=None)
    assert run["error"] is None, run["error"]
    assert run["tool_ok"] and run["query_exact"] and run["filters_exact"]
    assert run["titles_found"] == 1.0 and run["titles_shown"] == 1.0 and run["first_title_rank"] == 1
    assert run["must_contain"] == 1.0 and run["citations_valid"] == 1.0
    assert run["route_seconds"] is not None and run["total_seconds"] is not None
    assert "[Search details for this answer" in turn[1]

    why = {"question": "why is number 1 first?", "expected_tool": "llm_answer", "expected_query": None,
           "expected_filters": {}, "expected_titles": [], "expected_answer": None, "answer_must_contain": ["meaning"]}
    run, _turn = run_case(graph, why, [turn], encoder=None)
    assert run["tool_ok"] and run["must_contain"] == 1.0
    assert "1. Test film" in seen["history"][0][1]  # the direct answer saw the numbered order of turn 1
