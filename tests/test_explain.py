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
    rankings = {"ARD": {"bm25": [(3.0, {"uid": "ARD:1"}), (2.0, {"uid": "ARD:2"})],
                        "dense": [(0.9, {"uid": "ARD:2"})], "rrf": []}}
    assert branch_ranks(rankings) == {"ARD:1": {"bm25": 1}, "ARD:2": {"bm25": 2, "dense": 1}}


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
