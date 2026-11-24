"""The hand grading of benchmark answers (eval/benchmark/grading.py)."""

import json

import pytest

from eval.benchmark import grading


def runs():
    found = [{"uid": "ard:1", "title": "Usedom-Krimi"}, {"uid": "ard:2", "title": "Tatort"}]
    return [
        {"variant": "default", "id": "usedom", "repeat": 1, "turn": 1, "question": "crime from Usedom?",
         "category": "topic", "answer": "Usedom-Krimi [ard:1]", "found": found, "shown": [found[0]],
         "question_answer_similarity": 0.9},
        {"variant": "small", "id": "usedom", "repeat": 1, "turn": 1, "question": "crime from Usedom?",
         "category": "topic", "answer": "Tatort", "found": found, "shown": [], "question_answer_similarity": 0.4},
        {"variant": "default", "id": "chat1_search", "repeat": 1, "turn": 1, "conversation": "chat1",
         "question": "crime", "category": "follow-up", "answer": "first", "found": [], "shown": []},
        {"variant": "default", "id": "chat1_why", "repeat": 1, "turn": 2, "conversation": "chat1",
         "question": "why number 2?", "category": "result", "answer": "because", "found": [], "shown": []},
    ]


@pytest.fixture
def result(tmp_path):
    path = tmp_path / "benchmark_20261124T1200.json"
    path.write_text(json.dumps({"meta": {"created": "2026-11-24"}, "runs": runs()}), encoding="utf-8")
    return path


def test_items_hide_nothing_needed_and_add_chat_context(result):
    data = grading.items(result, "anna")
    assert len(data["items"]) == 4
    why = next(item for item in data["items"] if item["id"] == "chat1_why")
    assert why["earlier"] == [{"question": "crime", "answer": "first"}]
    assert "explanation" in why["criteria"]
    usedom = next(item for item in data["items"] if item["key"] == "default|usedom|1")
    assert "explanation" not in usedom["criteria"] and usedom["shown"] == ["ard:1"]
    # the order is the grader's own, and the same every time
    assert [i["key"] for i in grading.items(result, "anna")["items"]] == [i["key"] for i in data["items"]]


def test_save_checks_the_grade(result):
    with pytest.raises(ValueError):
        grading.save_grade(result, "anna", "default|usedom|1", {"criteria": {"correct": 4}})
    with pytest.raises(ValueError):
        grading.save_grade(result, "anna", "default|usedom|1", {"criteria": {"explanation": 1}})
    with pytest.raises(ValueError):
        grading.save_grade(result, "anna", "default|usedom|1", {"programmes": {"ard:9": 1}})
    with pytest.raises(ValueError):
        grading.save_grade(result, "anna", "nope|x|1", {})
    saved = grading.save_grade(result, "anna", "default|usedom|1",
                               {"criteria": {"correct": 1}, "programmes": {"ard:1": 1, "ard:2": 3}})
    assert saved["graded"] == 1
    assert grading.read_grades(result, "anna")["default|usedom|1"]["programmes"] == {"ard:1": 1, "ard:2": 3}


def test_only_plain_result_names(result):
    folder = result.parent
    assert grading.result_path(result.name, folder) == result
    for name in ("../secret.json", "benchmark_x.csv", "benchmark_x_grades.json", "benchmark_missing.json", None):
        with pytest.raises(ValueError):
            grading.result_path(name, folder)
    with pytest.raises(ValueError):
        grading.grader_name("../../etc")
    assert grading.grader_name("  Anna  B ") == "anna b"


def test_summary_per_setup_agreement_and_similarity(result):
    for grader, small in (("anna", 3), ("bo", 2)):
        grading.save_grade(result, grader, "default|usedom|1",
                           {"criteria": {"correct": 1, "relevant": 1}, "programmes": {"ard:1": 1, "ard:2": 3}})
        grading.save_grade(result, grader, "small|usedom|1",
                           {"criteria": {"correct": small, "relevant": 3}, "programmes": {"ard:1": 3, "ard:2": 1},
                            "failure": "ranking"})
    summary = grading.summarize(result)
    default = next(v for v in summary["variants"] if v["variant"] == "default")
    small = next(v for v in summary["variants"] if v["variant"] == "small")
    assert default["criteria"]["correct"] == {"n": 2, "mean": 1.0, "share_1": 1.0, "share_2": 0.0, "share_3": 0.0}
    assert default["human_ndcg"] == 1.0 and default["human_precision"] == 0.5
    assert small["human_ndcg"] < 1.0 and small["failures"] == {"ranking": 2}
    assert summary["agreement"]["relevant"]["exact"] == 1.0
    assert summary["agreement"]["correct"]["exact"] == 0.5
    assert summary["similarity"]["question_answer_similarity"]["roc_auc"] == 1.0


def test_weighted_kappa():
    assert grading.weighted_kappa([1, 2, 3], [1, 2, 3]) == 1.0
    assert grading.weighted_kappa([1, 3], [3, 1]) < 0
    assert grading.weighted_kappa([1, 1], [1, 1]) is None
    assert grading.weighted_kappa([1], [1]) is None
