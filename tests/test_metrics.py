import math

import pytest

from eval.metrics import (
    citation_metrics,
    citations,
    constraint_satisfaction,
    dcg,
    evaluate_rankings,
    hit_at_k,
    mean,
    ndcg_for_ranking,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    roc_auc,
    route_score,
    satisfies,
    tool_confusion,
)

JUDGMENTS = {"a": 3, "b": 0, "c": 2, "d": 1}


def test_dcg_matches_formula():
    assert dcg([3, 2], k=10) == pytest.approx(7 + 3 / math.log2(3))
    with pytest.raises(ValueError):
        dcg([4])


def test_ndcg_is_one_for_the_ideal_order_and_lower_otherwise():
    assert ndcg_for_ranking(["a", "c", "d", "b"], JUDGMENTS) == pytest.approx(1.0)
    assert 0 < ndcg_for_ranking(["b", "d", "c", "a"], JUDGMENTS) < 1
    assert ndcg_for_ranking(["a"], {"a": 0}) == 0.0


def test_ndcg_ideal_uses_judged_programmes_missing_from_the_ranking():
    # "c" is relevant but not retrieved, so a perfect top-1 is still below 1.
    assert ndcg_for_ranking(["a"], {"a": 3, "c": 3}, k=10) < 1


def test_binary_metrics_use_the_relevance_threshold():
    ranking = ["b", "d", "a", "x"]
    assert precision_at_k(ranking, JUDGMENTS, k=4) == pytest.approx(2 / 4)
    assert precision_at_k(ranking, JUDGMENTS, k=4, relevant_grade=2) == pytest.approx(1 / 4)
    assert recall_at_k(ranking, JUDGMENTS, k=4) == pytest.approx(2 / 3)
    assert recall_at_k(ranking, {"a": 0}, k=4) == 0.0
    assert hit_at_k(ranking, JUDGMENTS, k=1) == 0.0
    assert hit_at_k(ranking, JUDGMENTS, k=2) == 1.0
    assert reciprocal_rank(ranking, JUDGMENTS) == pytest.approx(1 / 2)
    assert reciprocal_rank(ranking, JUDGMENTS, relevant_grade=3) == pytest.approx(1 / 3)
    assert reciprocal_rank(["x"], JUDGMENTS) == 0.0


def test_evaluate_rankings_reports_every_metric_per_method():
    result = evaluate_rankings({"bm25": ["a", "c"], "dense": ["b"]}, JUDGMENTS, k=10)
    assert set(result) == {"dcg@10", "ndcg@10", "recall@10", "mrr"}
    assert result["mrr"] == {"bm25": 1.0, "dense": 0.0}
    assert result["recall@10"]["bm25"] == pytest.approx(2 / 3, abs=1e-6)


def test_route_score_counts_precision_and_recall_of_the_fields():
    expected = {"name": "search_db", "arguments": {"source": "ard", "genres": "drama"}}
    extra = route_score(expected, {"name": "search_db",
                                   "arguments": {"source": "ARD", "genres": "Drama", "rating": "4"}})
    assert extra["tool"] and not extra["exact"]
    assert extra["recall"] == 1.0 and extra["precision"] == pytest.approx(2 / 3)
    assert route_score(expected, {"name": "search_db",
                                  "arguments": {"genres": "drama", "source": "ard"}})["exact"]
    chat = {"name": "llm_answer", "arguments": {}}
    assert route_score(chat, chat)["exact"] and route_score(chat, chat)["f1"] == 1.0
    assert route_score(chat, None) == {"parsed": False, "tool": False, "exact": False,
                                       "precision": 0.0, "recall": 0.0, "f1": 0.0}


def test_tool_confusion_counts_expected_against_chosen():
    search = {"name": "search_db", "arguments": {}}
    chat = {"name": "llm_answer", "arguments": {}}
    counts = tool_confusion([(search, search), (search, chat), (chat, None), (search, search)])
    assert counts[("search_db", "search_db")] == 2
    assert counts[("search_db", "llm_answer")] == 1
    assert counts[("llm_answer", None)] == 1


def test_constraints_check_equality_containment_and_ranges():
    programme = {"source": "ARD", "genres": ["War", "Drama"], "releaseDate": "1998-04-01",
                 "duration": 95, "cast": "Tom Cruise, Nicole Kidman"}
    assert satisfies(programme, {"source": "ard", "genres": {"equals": "drama"}})
    assert satisfies(programme, {"cast": {"contains": "cruise"}, "releaseDate": {"min": 1991}})
    assert not satisfies(programme, {"releaseDate": {"max": 1990}})
    assert not satisfies(programme, {"duration": {"max": 60}})
    assert not satisfies(programme, {"source": "3cat"})
    assert not satisfies(programme, {"rating": {"min": 3}})  # missing value fails


def test_constraint_satisfaction_is_a_share_of_the_results():
    programmes = [{"source": "ard"}, {"source": "3cat"}, {"source": "ARD"}, {}]
    assert constraint_satisfaction(programmes, {"source": "ard"}) == pytest.approx(2 / 4)
    assert constraint_satisfaction([], {"source": "ard"}) is None


def test_citation_metrics():
    answer = "Try [ard:1]. Or [ard:2] and [made:up]. Again [ard:1]."
    assert citations(answer) == ["ard:1", "ard:2", "made:up"]
    result = citation_metrics(answer, ["ard:1", "ard:2", "ard:3", "ard:4"], relevant_ids=["ard:1", "ard:3"])
    assert result["cited"] == 3
    assert result["valid"] == pytest.approx(2 / 3)
    assert result["context_coverage"] == pytest.approx(2 / 4)
    assert result["relevant_precision"] == pytest.approx(1 / 3)
    assert result["relevant_recall"] == pytest.approx(1 / 2)
    assert citation_metrics("no citations", ["ard:1"])["valid"] is None


def test_roc_auc():
    assert roc_auc([0.9, 0.8, 0.2, 0.1], [True, True, False, False]) == 1.0
    assert roc_auc([0.1, 0.9], [True, False]) == 0.0
    assert roc_auc([0.5, 0.5], [True, False]) == 0.5
    assert roc_auc([0.5], [True]) is None


def test_mean_skips_missing_values():
    assert mean([1, None, 3]) == 2.0
    assert mean([None]) is None
