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
    assert default["criteria"]["correct"] == {"n": 2, "cant_assess": 0, "mean": 1.0, "share_1": 1.0, "share_2": 0.0, "share_3": 0.0}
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


def test_cant_assess_is_counted_apart_and_left_out(result):
    grading.save_grade(result, "anna", "default|usedom|1",
                       {"criteria": {"correct": "na", "supported": 1, "language": 3},
                        "programmes": {"ard:1": "na", "ard:2": 1}})
    grading.save_grade(result, "bo", "default|usedom|1",
                       {"criteria": {"correct": 2, "supported": 1}, "programmes": {"ard:1": 3, "ard:2": 1}})
    with pytest.raises(ValueError):  # supported is yes or no, not partly
        grading.save_grade(result, "anna", "default|usedom|1", {"criteria": {"supported": 2}})
    summary = grading.summarize(result)
    default = summary["variants"][0]["criteria"]
    assert default["correct"]["n"] == 1 and default["correct"]["cant_assess"] == 1 and default["correct"]["mean"] == 2.0
    assert default["supported"]["share_1"] == 1.0 and default["language"]["share_3"] == 1.0
    # the programme anna could not assess is not compared with bo's grade
    assert summary["agreement"]["programmes"]["pairs"] == 1
    assert summary["agreement"]["correct"]["pairs"] == 0


def test_human_ranking_skips_cant_assess():
    found = [{"uid": "a"}, {"uid": "b"}, {"uid": "c"}]
    assert grading.human_ranking(found, {"a": "na", "b": 1, "c": 3}) == (1.0, 0.5)
    assert grading.human_ranking(found, {"a": "na"}) == (None, None)


def test_items_show_the_full_context_and_reply_language(tmp_path):
    context = ("Search interpretation:\n- Text query: crime usedom\n\n"
               "- [ard:1] Usedom-Krimi (2023)\n  Source: ard\n  Subtitles: ['de']\n  A long description\n"
               "- [ard:2] Tatort (2021)\n  Source: ard")
    run = {"variant": "default", "id": "x", "repeat": 1, "question": "krimi", "language": "da",
           "response_language": "en", "answer": "...", "context": context,
           "found": [{"uid": "ard:1", "title": "Usedom-Krimi"}, {"uid": "ard:2", "title": "Tatort"}]}
    path = tmp_path / "benchmark_x.json"
    path.write_text(json.dumps({"runs": [run, dict(run, id="y", response_language=None, context=None)]}))
    items = {item["id"]: item for item in grading.items(path, "anna")["items"]}
    x = items["x"]
    assert x["context"] == "Search interpretation:\n- Text query: crime usedom"
    assert x["found"][0]["source_text"].endswith("A long description")
    assert "Subtitles" in x["found"][0]["source_text"] and x["found"][1]["source_text"].startswith("- [ard:2]")
    assert x["reply_language"]["code"] == "en" and "chosen" in x["reply_language"]["why"]
    y = items["y"]
    assert y["reply_language"]["code"] == "da" and y["found"][0]["source_text"] is None and not y["has_context"]
