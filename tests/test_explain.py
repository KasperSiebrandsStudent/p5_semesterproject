"""The plain explanations on the chat page (retrieval/explain.py)."""

from retrieval.explain import branch_ranks, checks, constraints, funnel, merge_funnels, no_results_message

FILTERS = {"source": "ard", "audio_language": "de", "max_duration_minutes": 30, "query": "news"}
CATALOGUE = [
    {"uid": "ARD:1", "source": "ard", "audio_languages": ["de"], "duration": 600},    # meets both
    {"uid": "ARD:2", "source": "ard", "audio_languages": ["de"], "duration": 5400},   # too long
    {"uid": "ARD:3", "source": "ard", "audio_languages": ["en"], "duration": 900},    # wrong audio
    {"uid": "ARD:4", "source": "ard", "audio_languages": ["en"], "duration": 7200},   # fails both
]


def test_constraints_leave_out_the_search_text_and_say_what_is_wanted():
    items = constraints(FILTERS)
    assert [item["field"] for item in items] == ["source", "audio_language", "max_duration_minutes"]
    assert [item["wanted"] for item in items] == ["ARD", "German audio", "at most 30 min"]


def test_checks_say_which_requirement_a_programme_fails_and_its_value():
    result = {item["field"]: item for item in checks(CATALOGUE[1], FILTERS)}
    assert result["audio_language"]["ok"] and result["audio_language"]["actual"] == "German"
    assert not result["max_duration_minutes"]["ok"]
    assert result["max_duration_minutes"]["actual"] == "90 min"


def test_funnel_counts_each_step_and_what_dropping_one_would_give():
    result = funnel(CATALOGUE, {k: v for k, v in FILTERS.items() if k != "source"})
    assert result["total"] == 4
    assert [(step["wanted"], step["remaining"]) for step in result["steps"]] == [
        ("German audio", 2), ("at most 30 min", 1)]
    assert result["matched"] == 1
    # one programme fails only the audio, one fails only the length
    assert {r["wanted"]: r["would_match"] for r in result["relax"]} == {"German audio": 1, "at most 30 min": 1}


def test_no_results_message_names_the_blocking_requirement_and_the_way_out():
    strict = {"audio_language": "de", "max_duration_minutes": 5}
    merged = merge_funnels({"ARD": funnel(CATALOGUE, strict)})
    message = no_results_message(merged)
    assert "No programme met all of your requirements (German audio, at most 5 min)" in message
    assert 'none were left after "at most 5 min"' in message
    assert 'Without "at most 5 min", 2 programmes would match' in message


def test_no_results_message_when_the_words_not_the_requirements_failed():
    merged = merge_funnels({"ARD": funnel(CATALOGUE, {"audio_language": "de"})})
    assert "2 programmes meet your requirements" in no_results_message(merged, "space")


def test_no_constraints_or_empty_catalogue_keep_the_plain_message():
    assert funnel(CATALOGUE, {"query": "news"}) is None
    plain = "I couldn't find any programmes that match your request."
    assert no_results_message(None).startswith(plain)
    assert no_results_message(merge_funnels({"ARD": funnel([], {"audio_language": "de"})})).startswith(plain)


def test_branch_ranks_keep_each_programmes_own_rank_per_search():
    rankings = {"ARD": {"bm25": [(3.0, {"uid": "ARD:1", "title": "A"}), (2.0, {"uid": "ARD:2", "title": "B"})],
                        "dense": [(0.9, {"uid": "ARD:2", "title": "B"})], "rrf": [(0.03, {"uid": "ARD:2", "title": "B"})]}}
    assert branch_ranks(rankings) == {
        "ARD:1": {"title": "A", "source": "ARD", "bm25": 1},
        "ARD:2": {"title": "B", "source": "ARD", "bm25": 2, "dense": 1, "rrf": 1},
    }


def test_demo_lists_its_recordings_and_marks_a_replay_of_another_question():
    from ui.demo import QUESTIONS, DemoJobs

    assert QUESTIONS and all(isinstance(q, str) for q in QUESTIONS)
    jobs = DemoJobs(speed=1e9)  # finish at once
    exact = jobs.get(jobs.start(QUESTIONS[0]))
    assert exact["status"] == "complete" and "replay_of" not in exact
    assert "explanation" in exact["result"]
    other = jobs.get(jobs.start("something nobody recorded about penguins"))
    assert other["replay_of"] in QUESTIONS


def test_a_cached_index_with_old_live_slots_is_built_again(monkeypatch, tmp_path):
    import pickle

    from retrieval import bm25
    from retrieval.bm25_core import BM25

    catalogue = [{"uid": "ARD:1", "title": "Tatort", "description": "Krimi"}]
    stale = BM25(catalogue + [{"uid": "ARD:2", "title": "Tagesschau", "live": True,
                               "start_time": "2026-11-17T15:00:00+01:00"}],
                 field_config=bm25.load_metadata_mapping())
    (tmp_path / "ARD.pkl").write_bytes(pickle.dumps(stale))
    monkeypatch.setattr(bm25, "project_path", lambda value: tmp_path)
    monkeypatch.setattr(bm25, "load_source", lambda name: catalogue)

    search = object.__new__(bm25.BM25Search)
    index = search._load_or_build_index("ARD")
    assert [m["uid"] for m in index.movies] == ["ARD:1"]


def test_why_does_not_claim_a_word_match_without_search_words():
    from retrieval.explain import why

    ranks = {"ARD:1": {"bm25": 1}}
    assert why("ARD:1", ranks)["bm25"] == 1
    plain = why("ARD:1", ranks, searched_words=False)
    assert plain["bm25"] is None and plain["requirements_only"]


def test_constraint_rules_turn_filters_into_eval_metrics_rules():
    from retrieval.explain import constraint_rules

    rules = constraint_rules({"source": "ard", "audio_language": "de", "max_duration_minutes": 30,
                              "query": "news", "live": "now"})
    assert rules == {"source": {"equals": "ard"}, "audio_languages": {"equals": "de"},
                     "duration": {"max": 1800.0}}


def test_answer_metrics_share_meeting_requirements_and_valid_citations():
    from retrieval.explain import answer_metrics

    passed = CATALOGUE[:2]  # ARD:1 meets both, ARD:2 is too long
    result = answer_metrics("See [ARD:1] and [ARD:9].", passed, {"audio_language": "de", "max_duration_minutes": 30})
    assert result["requirements"] == {"rules": 2, "checked": 2, "share": 0.5}
    assert result["citations"]["valid"] == 0.5          # ARD:9 was never given to the answer
    assert result["citations"]["context_coverage"] == 0.5
    assert answer_metrics("", passed, {"query": "news"})["requirements"]["share"] is None


def test_router_reports_read_evaluations_and_benchmarks(monkeypatch, tmp_path):
    import json

    from eval import router_reports

    (tmp_path / "eval_x_test.json").write_text(json.dumps({
        "model": "x", "split": "test", "scores": {"all": {"exact": 0.9, "n": 10}},
        "confusion": [{"expected": "search_db", "got": "search_db", "count": 10}]}))
    (tmp_path / "benchmark_test.json").write_text(json.dumps({"split": "test", "results": {
        "base": {"model": "b", "scores": {"all": {"exact": 0.0}}},
        "finetuned": {"model": "f", "scores": {"all": {"exact": 0.9}}}}}))
    monkeypatch.setattr(router_reports, "project_path", lambda folder: tmp_path)
    monkeypatch.setattr(router_reports, "FOLDERS", ("one",))
    reports = router_reports.router_reports()
    names = sorted(r["name"] for r in reports)
    assert names == ["b (base, benchmark)", "f (finetuned, benchmark)", "x"]
    assert next(r for r in reports if r["name"] == "x")["confusion"][0]["count"] == 10


def test_router_evaluation_counts_the_tool_matrix_over_every_question():
    from finetune.evaluate import evaluate

    rows = [{"question": q, "kind": "k", "language": "en", "call": {"name": tool, "arguments": {}}}
            for q, tool in (("hi", "llm_answer"), ("tatort", "search_db"), ("boats", "search_db"))]
    answers = {"hi": None, "tatort": {"name": "search_db", "arguments": {}}, "boats": {"name": "llm_answer", "arguments": {}}}
    report = evaluate(lambda question: answers[question], "fake", rows)
    matrix = {(row["expected"], row["got"]): row["count"] for row in report["confusion"]}
    assert matrix == {("llm_answer", None): 1, ("search_db", "search_db"): 1, ("search_db", "llm_answer"): 1}


def test_filter_view_shows_what_the_requirements_removed_and_what_moved_up():
    from retrieval.explain import filter_view

    a, b, c, d = CATALOGUE  # a meets both; b too long; c wrong audio; d fails both
    rankings = {"ARD": {"before": [(1, b), (1, a), (1, c)], "rrf": [(1, a), (1, {"uid": "ARD:9", "title": "New"})]}}
    view = filter_view(rankings, {"audio_language": "de", "max_duration_minutes": 30, "query": "x"})
    assert view["requirements"] == ["German audio", "at most 30 min"]
    rows = {row["uid"]: row for row in view["before"]}
    assert rows["ARD:1"]["kept"] and rows["ARD:1"]["fails"] == []
    assert not rows["ARD:2"]["kept"] and rows["ARD:2"]["fails"] == [{"wanted": "at most 30 min", "actual": "90 min"}]
    assert [(r["uid"], r["was"]) for r in view["after"]] == [("ARD:1", 2), ("ARD:9", None)]
    assert filter_view(rankings, {"query": "x"}) is None


def test_sort_view_compares_the_original_rankings_with_the_final_order():
    from retrieval.explain import sort_view

    ranks = {"ARD:1": {"title": "A", "source": "ARD", "bm25": 2, "dense": 1, "rrf": 1},
             "ARD:2": {"title": "B", "source": "ARD", "bm25": 1, "rrf": 2},
             "ARD:3": {"title": "C", "source": "ARD", "dense": 2}}
    entries = [{"movie": {"uid": "ARD:1", "title": "A", "source": "ard"}},
               {"movie": {"uid": "ARD:2", "title": "B", "source": "ard"}}]
    view = sort_view(entries, ranks, cited=["ARD:1"])
    assert [(r["uid"], r["bm25"], r["dense"], r["final"], r["cited"]) for r in view["rows"]] == [
        ("ARD:1", 2, 1, 1, True), ("ARD:2", 1, None, 2, False)]
    assert [r["uid"] for r in view["dropped"]] == ["ARD:3"]


def test_matched_words_name_the_exact_words_per_field_best_field_first():
    from retrieval.explain import matched_words

    movie = {"title": "Der Usedom-Krimi", "description": "Ein Krimi auf der Insel Usedom", "genres": ["Krimi"]}
    found = matched_words(movie, "krimi usedom de")
    # each word once, in the highest weighted field that has it; "de" is too short to explain anything
    assert found == [{"field": "title", "label": "title", "words": ["krimi", "usedom"]}]
    assert matched_words(movie, "space opera") == []
    assert matched_words(movie, "") == []


def test_why_carries_the_words_and_meaning_and_drops_them_without_search_words():
    from retrieval.explain import why

    words = [{"field": "title", "label": "title", "words": ["krimi"]}]
    ranks = {"ARD:1": {"bm25": 2, "dense": 5}}
    found = why("ARD:1", ranks, words=words, cosine=0.71234)
    assert found["words"] == words and found["cosine"] == 0.712 and found["bm25"] == 2
    filters_only = why("ARD:1", ranks, searched_words=False, words=words, cosine=0.7)
    assert filters_only["words"] == [] and filters_only["cosine"] is None and filters_only["requirements_only"]


def test_weighing_splits_the_final_list_by_what_found_each_programme():
    from retrieval.explain import weighing

    ranks = {"a": {"bm25": 1, "dense": 3}, "b": {"bm25": 2}, "c": {"dense": 1}}
    merged = [{"uid": "a"}, {"uid": "b"}, {"uid": "c"}, {"uid": "d"}]
    assert weighing(merged, ranks) == {"both": 1, "words": 1, "meaning": 1, "other": 1}
