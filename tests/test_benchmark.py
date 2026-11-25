"""The CSV benchmark (eval/benchmark/): every part without the models, then one chat through the graph."""
import pytest

from eval.benchmark import cases, scores, setups, stats, summary
from eval.benchmark.labels import summarize_labels
from eval.benchmark.run import timing

EXAMPLE = "eval/cases/benchmark.csv"  # the small example set (the benchmark itself runs the V2 questions)


def write(tmp_path, text):
    path = tmp_path / "cases.csv"
    path.write_text(text, encoding="utf-8")
    return path


def case(**overrides):
    """A case with nothing to check, and the given expectations."""
    base = {"id": "q", "question": "q", "expected_tool": None, "expected_query": None, "expected_filters": None,
            "expected_titles": {}, "expected_no_results": None, "expected_answer": None, "answer_must_contain": []}
    return {**base, **overrides}


# --- cases.py -----------------------------------------------------------------

def test_the_example_csv_is_valid():
    rows = cases.read_cases(EXAMPLE)
    assert {row["expected_tool"] for row in rows} == {"search_db", "llm_answer"}
    assert next(row for row in rows if row["id"] == "usedom")["expected_titles"] == {"Usedom-Krimi": 3}
    assert next(row for row in rows if row["id"] == "nothing")["expected_no_results"] is True
    chat = next(chat for chat in cases.conversations(rows) if len(chat) > 1)
    assert [row["id"] for row in chat] == ["chat1_search", "chat1_why", "chat1_refine"]


def test_filters_and_graded_titles():
    assert cases.parse_filters("source=ard; max_duration_minutes=30") == {"source": "ard", "max_duration_minutes": "30"}
    assert cases.parse_filters("none") == {} and cases.parse_filters("") is None
    assert cases.parse_titles("Tatort=3 | Polizeiruf | Mission: Impossible=2") == {
        "Tatort": 3, "Polizeiruf": 1, "Mission: Impossible": 2}


def test_a_bad_row_fails_before_the_models_load(tmp_path):
    with pytest.raises(ValueError, match="expected_tool"):
        cases.read_cases(write(tmp_path, "question,expected_tool\nhi,search\n"))
    with pytest.raises(ValueError, match="unknown columns"):
        cases.read_cases(write(tmp_path, "question,expected_tol\nhi,llm_answer\n"))
    with pytest.raises(ValueError, match="line 2: filter"):
        cases.read_cases(write(tmp_path, "question,expected_filters\nhi,source ard\n"))
    with pytest.raises(ValueError, match="grades"):
        cases.read_cases(write(tmp_path, "question,expected_titles\nhi,Tatort=7\n"))


# --- setups.py ----------------------------------------------------------------

def test_variants_are_every_combination_named_by_what_differs():
    found = setups.variants(["default", "small"], ["hybrid", "bm25"], [None, 20], [None], [False])
    assert [v["name"] for v in found] == ["default", "default|search=20", "default|bm25", "default|bm25|search=20",
                                          "small", "small|search=20", "small|bm25", "small|bm25|search=20"]
    small = found[4]
    assert small["router"] == small["answer_model"] == "gemma4:e4b"
    assert found[0]["router"] == "functiongemma" and found[0]["answer_model"] == "gpt-oss:20b"
    assert found[0]["search_limit"] == setups.chat_defaults()["search_limit"]
    with pytest.raises(ValueError, match="unknown setup"):
        setups.variants(["huge"])


def test_a_variant_changes_the_pipeline_and_puts_it_back():
    from models import llm
    from orchestrator import nodes
    from retrieval import bm25 as retrieval_bm25
    from retrieval.bm25 import BM25Search

    class Router:
        use_rules = False

    search, router = BM25Search.__new__(BM25Search), Router()
    before = (llm.MODEL, nodes.INDEX_METHOD_CONFIG["limit_per_source"], retrieval_bm25.FINAL_RESULTS)
    variant = dict(setups.variants(["default"], ["dense"], [20], [7], [True])[0], answer_model=llm.MODEL)
    with setups.applied(variant, search, router):
        assert nodes.INDEX_METHOD_CONFIG["limit_per_source"] == 20 and retrieval_bm25.FINAL_RESULTS == 7
        assert search.retrievers == ("dense",) and router.use_rules is True
    assert (llm.MODEL, nodes.INDEX_METHOD_CONFIG["limit_per_source"], retrieval_bm25.FINAL_RESULTS) == before
    assert search.retrievers == ("bm25", "dense") and router.use_rules is False


# --- scores.py ----------------------------------------------------------------

def test_route_scores_tool_words_and_each_filter():
    wanted = case(expected_tool="search_db", expected_query="crime Usedom",
                  expected_filters={"source": "ard", "max_duration_minutes": "30"})
    got = {"route": {"tool": "search_db", "query": "usedom crime film",
                     "filters": {"source": "ARD", "max_duration_minutes": 30, "audio_language": "de", "live": None}}}
    result = scores.score_route(wanted, got)
    assert result["tool_ok"] and not result["query_exact"] and result["query_f1"] == 0.8
    assert result["filters_recall"] == 1.0 and result["filters_precision"] == 2 / 3
    assert result["filters_extra"] == ["audio_language=de"] and result["filters_missing"] == []
    assert scores.score_route(case(), {"route": {"tool": "llm_answer"}})["tool_ok"] is None


def test_search_scores_graded_titles_in_the_answer_context_and_the_top_list():
    wanted = case(expected_titles={"Usedom-Krimi": 3, "Tatort": 1})
    observation = {"found": [{"title": "Nikita"}, {"title": "Der Usedom-Krimi"}],
                   "shown": [{"title": "Der Usedom-Krimi"}],
                   "ranking": [{"title": "Der Usedom-Krimi"}, {"title": "Nikita"}, {"title": "Tatort: Murot"}]}
    result = scores.score_search(wanted, observation)
    assert result["found_first_rank"] == 2 and result["found_reciprocal_rank"] == 0.5
    assert result["found_recall"] == 0.5 and result["titles_missing"] == ["Tatort"]
    assert result["ranking_recall"] == 1.0 and result["ranking_first_rank"] == 1
    assert 0 < result["found_ndcg"] < result["ranking_ndcg"] <= 1
    assert result["titles_shown"] == 0.5


def test_answer_scores_no_results_and_grounded_explanations():
    observation = {"answer": "Nothing fits; try without the year.", "citations": {"cited": 0}, "shown": []}
    assert scores.score_answer(case(expected_no_results=True), observation)["no_results_ok"] is True
    details = "[Search details for this answer]\n1. Nikita (ARD): meaning search #1\n2. Krimi (ARD): meaning search #3"
    why = {"answer": "Number 2 was #3 in the meaning search, and #9 in nothing.", "path": "direct_answer"}
    assert scores.score_answer(case(), why, details)["explanation_grounded"] == 2 / 3
    assert scores.score_answer(case(answer_must_contain=["usedom", "FSK12"]),
                               {"answer": "On Usedom."})["must_contain"] == 0.5


def test_timing_from_the_trace():
    record = {"timing": {"total_seconds": 9.0, "marks": {"llm_called": 3.0, "llm_start_writing": 4.5},
                         "steps": [{"title": "Route query", "seconds": 0.2}, {"title": "Write answer", "seconds": 5.0}]}}
    result = timing(record)
    assert result["route_seconds"] == 0.2 and result["answer_seconds"] == 5.0
    assert result["first_token_seconds"] == 4.5 and result["llm_wait_seconds"] == 1.5


# --- stats.py and summary.py --------------------------------------------------

def test_spread_interval_and_mcnemar():
    assert stats.spread([4, 1, 2, 3, None]) == {"n": 4, "mean": 2.5, "median": 2.5, "min": 1, "max": 4,
                                                 "p95": 4, "std": 1.291}
    low, high = stats.bootstrap_ci([0, 1] * 20)
    assert low < 0.5 < high
    same = stats.mcnemar([(True, True), (False, False)])
    assert same["p_value"] == 1.0
    better = stats.mcnemar([(False, True)] * 10 + [(True, True)] * 5)
    assert better["only_second_right"] == 10 and better["p_value"] < 0.01


def runs_of_two_setups():
    def run(variant, id_, ok, language, seconds, found):
        return {"variant": variant, "id": id_, "repeat": 1, "turn": 1, "language": language, "tool_ok": ok,
                "total_seconds": seconds, "found": found, "shown": found[:1],
                "token_stages": {"Route": {"input_tokens": 10}}}
    ard, cat = {"source": "ARD", "title": "a"}, {"source": "3Cat", "title": "b"}
    return [run("default", "q1", True, "da", 2.0, [ard, cat]), run("default", "q2", False, "en", 4.0, [cat]),
            run("small", "q1", False, "da", 1.0, [ard]), run("small", "q2", False, "en", 1.5, [])]


def test_summary_per_variant_and_group():
    rows = {(row["variant"], row["by"], row["value"]): row for row in summary.summarize(runs_of_two_setups(), 200)}
    everything = rows[("default", "all", "all")]
    assert everything["tool_ok"] == 0.5 and everything["tool_ok_n"] == 2
    assert everything["total_seconds"]["median"] == 3.0
    assert everything["tokens_per_stage"]["Route"]["mean"] == 10
    assert rows[("default", "language", "da")]["tool_ok"] == 1.0
    assert rows[("small", "turn", "first")]["runs"] == 2


def test_broadcaster_exposure_and_comparison():
    exposure = summary.broadcasters(runs_of_two_setups())
    ard = next(row for row in exposure["broadcasters"] if row["variant"] == "default" and row["broadcaster"] == "ARD")
    assert ard["found"] == 1 and ard["shown"] == 1 and ard["mean_position"] == 1 and ard["share_of_found"] == 0.3333
    cat = next(row for row in exposure["broadcasters"] if row["variant"] == "default" and row["broadcaster"] == "3Cat")
    assert cat["found"] == 2 and cat["mean_position"] == 1.5 and cat["questions"] == 2
    pair = summary.compare(runs_of_two_setups())[0]
    assert pair["first"] == "default" and pair["second"] == "small" and pair["questions"] == 2
    assert pair["tool_ok"]["only_first_right"] == 1 and pair["total_seconds_difference"] == -1.75


# --- labels.py ----------------------------------------------------------------

def test_hand_labels_give_shares_and_agreement_with_similarity():
    rows = [{"variant": "default", "human_label": "correct", "failure_category": "", "question_answer_similarity": "0.9"},
            {"variant": "default", "human_label": "wrong", "failure_category": "title", "question_answer_similarity": "0.4"},
            {"variant": "default", "human_label": "", "failure_category": "", "question_answer_similarity": "0.1"}]
    result = summarize_labels(rows)
    assert result["labelled"] == 2
    assert result["variants"][0]["correct_share"] == 0.5 and result["variants"][0]["failure_categories"] == {"title": 1}
    assert result["agreement"]["question_answer_similarity"] == {"pairs": 2, "roc_auc": 1.0}


# --- the whole chain, through the real graph with stand-in models ------------

def test_a_chat_runs_through_the_graph_and_the_next_turn_gets_the_search_details(monkeypatch):
    from eval.benchmark.__main__ import run_all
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
    seen = {}

    def write_answer(query, context, trace, **kwargs):
        trace.step("Write answer")
        return "Here is Test film [ARD:1]."

    def direct(**kwargs):
        seen["history"] = kwargs["history"]
        return "Number 1 was #1 in the meaning search."

    monkeypatch.setattr("orchestrator.nodes.write_answer", write_answer)
    monkeypatch.setattr("orchestrator.nodes.generate_llm_answer", direct)
    monkeypatch.setattr("orchestrator.nodes.ask_llm", lambda **kwargs: kwargs["user_input"])  # follow-up unchanged
    monkeypatch.setattr("retrieval.bm25.score_answer", lambda *_, **__: [])
    monkeypatch.setattr("models.llm.ensure_model", lambda: None)
    search = BM25Search.__new__(BM25Search)
    search.dense = True
    search.indexes = {"ARD": BM25([FILM, LONG_FILM])}
    search.dense_indexes = {"ARD": FixtureDenseIndex()}

    class Routers:
        def get(self, name, think=None):
            return router

    chat = [
        case(id="first", question="a film under 30 minutes", conversation="c", expected_tool="search_db",
             expected_query="film", expected_filters={"max_duration_minutes": "30"},
             expected_titles={"Test film": 3}, answer_must_contain=["Test film"]),
        case(id="why", question="why is number 1 first?", conversation="c", expected_tool="llm_answer",
             expected_filters={}),
    ]
    for row in chat:
        row.update(language="en", category=None, human_label=None, failure_category=None, notes=None)
    variant = setups.variants(["default"])[0]
    runs = run_all(chat, [variant], search, Routers(), 1, lambda first, second: None)

    first, why = runs
    assert first["error"] is None, first["error"]
    assert first["tool_ok"] and first["query_exact"] and first["filters_exact"] and first["path"] == "search"
    assert first["found_recall"] == 1.0 and first["found_first_rank"] == 1 and first["titles_shown"] == 1.0
    assert first["must_contain"] == 1.0 and first["citations_valid"] == 1.0
    assert first["route_seconds"] is not None and first["searches"] == 2
    assert first["found"][0]["source"] == "ARD"
    assert why["tool_ok"] and why["path"] == "direct_answer" and why["turn"] == 2
    assert why["explanation_grounded"] == 1.0
    assert "1. Test film" in seen["history"][0][1]  # the direct answer saw the numbered order of turn 1


def test_the_ablation_switches_one_search_off():
    from retrieval.bm25 import BM25Search
    from retrieval.bm25_core import BM25
    from tests.test_executions import FixtureDenseIndex

    keyword_hit = {"uid": "ARD:1", "title": "Boat film", "description": "boat"}
    meaning_hit = {"uid": "ARD:2", "title": "Sea story"}
    search = BM25Search.__new__(BM25Search)
    search.dense = True
    search.indexes = {"ARD": BM25([keyword_hit, meaning_hit])}

    class Dense(FixtureDenseIndex):
        def search(self, query, limit):
            return [(0.9, meaning_hit), (0.2, keyword_hit)]

    search.dense_indexes = {"ARD": Dense()}
    words = [({"mode": "search"}, "boat")]

    def ranked(retrievers):
        search.retrievers = retrievers
        return [movie["uid"] for _score, movie in search.search_rankings(words, limit_per_source=10)["ARD"]["rrf"]]

    assert ranked(("bm25",)) == ["ARD:1"]                  # keyword search only: the meaning hit is not found
    assert ranked(("dense",)) == ["ARD:2", "ARD:1"]        # meaning search only, in its own order
    assert set(ranked(("bm25", "dense"))) == {"ARD:1", "ARD:2"}


def test_ranked_title_precision_and_hit_include_empty_positions():
    result = scores.ranking_scores(["A", "other", "B"], {"A": 3, "B": 1}, 5)
    assert result["precision"] == 0.4
    assert result["recall"] == 1.0
    assert result["hit"] == 1.0
    assert scores.ranking_scores(["other"], {"A": 3}, 5)["hit"] == 0.0


def test_answer_and_faithfulness_reviews_are_independent():
    rows = [
        {"variant": "v", "human_label": "correct", "faithfulness_label": "supported", "answer_programmes_similarity": "0.8"},
        {"variant": "v", "human_label": "partial", "faithfulness_label": "unsupported", "answer_programmes_similarity": "0.3"},
        {"variant": "v", "faithfulness_label": "not_applicable"},
    ]
    result = summarize_labels(rows)
    assert result["variants"][0]["answer_error_rate"] == 0.5
    assert result["variants"][0]["faithfulness"]["supported_share"] == 0.5
    assert result["variants"][0]["faithfulness"]["assessed"] == 2
    assert result["faithfulness_agreement"]["v"] == {"pairs": 2, "roc_auc": 1.0}


def test_meaning_search_only_runs_no_keyword_search_or_fusion():
    from eval.tracing import Trace
    from retrieval.bm25 import BM25Search
    from retrieval.bm25_core import BM25
    from tests.test_executions import FixtureDenseIndex

    hit = {"uid": "ARD:2", "title": "Sea story"}
    search = BM25Search.__new__(BM25Search)
    search.dense, search.retrievers = True, ("dense",)
    search.indexes = {"ARD": BM25([hit])}

    class Dense(FixtureDenseIndex):
        def search(self, query, limit):
            return [(0.9, hit)]

    search.dense_indexes = {"ARD": Dense()}
    trace = Trace("sea")
    with trace.capture():
        search.search_rankings([({"mode": "search"}, "sea")], limit_per_source=10)
    names = [event["name"] for event in trace.record["operations"]]
    assert "Dense retrieval" in names and "BM25" not in names and "Reciprocal rank fusion" not in names


def test_a_step_that_runs_twice_is_added_up():
    record = {"timing": {"total_seconds": 5.0, "marks": {}, "steps": [
        {"title": "BM25 database search", "start": 0.0, "end": 1.0, "seconds": 1.0},
        {"title": "BM25 database search", "start": 1.0, "end": 3.5, "seconds": 2.5},
        {"title": "Write answer", "start": 3.5, "end": 5.0, "seconds": 1.5}]}}
    result = timing(record)
    assert result["search_seconds"] == 3.5 and result["answer_seconds"] == 1.5
    assert [part["seconds"] for part in result["components"]] == [1.0, 2.5, 1.5]


def test_explanation_check_confirms_titles_and_search_ranks():
    from eval.benchmark.scores import explanation_check
    details = ("[Search details for this answer]\nShown to the user as numbered cards, in this order:\n"
               "1. Nikita (ARD): exact-word search #1; meaning search #2\n"
               "2. Krimi (ARD): not in the exact-word top list; meaning search #1")
    assert explanation_check("Number 2, Krimi, was #1 in the meaning search.", details) == 1.0
    assert explanation_check("Number 2, Nikita, came second.", details) == 0.0          # wrong title for card 2
    assert explanation_check("Nikita was #1 in the meaning search.", details) == 0.0    # Nikita was #2 there
    assert explanation_check("Krimi is newer, so it is shown later.", details) is None  # no checkable claim
