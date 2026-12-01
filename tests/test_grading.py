"""The benchmark suite end to end with fake models: run, freeze, grade, final results."""

import json

import pytest

from eval.benchmark import final, freeze, grading, suite
from eval.benchmark import __main__ as cli


PROGRAMMES = {
    "usedom": [{"uid": "ard:1", "title": "Usedom-Krimi", "source": "ard"},
               {"uid": "ard:2", "title": "Tatort", "source": "ard"},
               {"uid": "zdf:3", "title": "Soko", "source": "zdf"}],
}


def context(found):
    return "Search interpretation:\n- Text query: crime\n\n" + "\n".join(
        f"- [{p['uid']}] {p['title']} (2020)\n  Source: {p['source']}\n  A description of {p['title']}" for p in found)


def fake_run_all(cases, variants, search, routers, repeats, similarity, progress=None, graphs=None, done=None, workers=1,
                 *, require_gpu=False):
    """What run_all returns, without models: the default setup finds the best order, the others a worse one."""
    runs = []
    for variant in variants:
        for case in cases:
            if progress:
                progress(variant, 1, case)
            found = PROGRAMMES.get(case["id"], [])
            if variant["name"] != "default":
                found = list(reversed(found))
            runs.append({
                "variant": variant["name"], "setup": variant["setup"], "repeat": 1, "turn": 1,
                **{key: case.get(key) for key in ("id", "question", "language", "response_language", "category",
                                                  "conversation", "expected_tool")},
                "answer": f"Here is {found[0]['title']} [{found[0]['uid']}] for you, and it is a film."
                if found else "Hello, I am ECHO and I can help you.",
                "found": found, "shown": found[:1], "context": context(found) if found else None,
                "path": "search" if found else "direct_answer",
                "tool_ok": True, "citations_valid": 1.0, "reply_language_ok": True,
                "question_answer_similarity": 0.8 if variant["name"] == "default" else 0.5,
                "total_seconds": 2.0, "query_to_answer_seconds": 1.5,
                "components": [{"component": "Route query", "start": 0.0, "end": 0.5, "seconds": 0.5}],
                "component_seconds": {"Route query": 0.5, "Write answer": 1.0},
            })
            if not variant.get("answer", True):  # routing and search only, as run_all does it
                runs[-1].update(answer=None, answer_skipped=True, shown=[], citations_valid=None,
                                reply_language_ok=None, question_answer_similarity=None,
                                query_to_answer_seconds=None, total_seconds=0.6,
                                component_seconds={"Route query": 0.5})
            if done:
                done(runs[-1])
    return runs


class FakeSearch:
    indexes = {}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A finished suite run of two questions in tmp_path, without the fine-tuning step."""
    cases = tmp_path / "cases.csv"
    cases.write_text("id,question,language,category,expected_tool,expected_titles,expected_filters\n"
                     "usedom,crime from Usedom?,en,topic,search_db,Usedom=3,source=ard\n"
                     "hello,hi,en,small-talk,llm_answer,,\n", encoding="utf-8")
    monkeypatch.setitem(suite.SETTINGS["benchmark"], "cases", str(cases))
    monkeypatch.setattr(cli, "load_pipeline", lambda: FakeSearch())
    monkeypatch.setattr(cli, "run_all", fake_run_all)
    monkeypatch.setattr(freeze, "LOCK", tmp_path / "frozen.lock")
    monkeypatch.setattr(freeze, "live_sources", lambda: [])
    monkeypatch.setitem(grading.grading_settings(), "overlap", 1)
    monkeypatch.setitem(grading.grading_settings(), "pool_overlap", 1)
    monkeypatch.setattr(grading, "results_folder", lambda: tmp_path)
    selected = suite.tags()
    path = suite.run_suite("v001_test", selected=selected, folder=tmp_path)
    return tmp_path / "v001_test", json.loads(path.read_text())


def test_the_plan_runs_each_pipeline_once():
    planned = suite.plan()
    names = [variant["name"] for variant in planned["variants"]]
    assert len(names) == len(set(names))
    # every experiment but the other whole pipelines includes the chat as it runs today, to compare with
    assert all("default" in variants for tag, variants in planned["experiments"].items()
               if tag != "pl2")
    assert "default|no-bm25:title" in planned["experiments"]["rt4"]
    assert "default|no-context:description" in planned["experiments"]["gn1"]
    assert planned["experiments"]["dm2"] == ["default", "gpt_oss", "gemma_router"]
    assert planned["graded_experiments"] == ["pl1", "pl2"]
    assert [planned["experiments"][t] for t in ("pl1", "pl2")] == [["default"], ["fg_gemma"]]
    assert "pl3" not in planned["experiments"]
    assert planned["finetune"] is None and planned["experiments"]["dm1"] == ["base_router", "default"]


def test_only_the_ticked_experiments_run():
    planned = suite.plan(selected=["dm2", "rt1"])
    assert list(planned["experiments"]) == ["dm2", "rt1"] and planned["finetune"] is None
    assert planned["graded_experiments"] == []  # no pl pipeline ticked: no answers to grade
    assert {v["name"] for v in planned["variants"]} == {"default", "gpt_oss", "gemma_router", "default|bm25",
                                                       "default|dense"}
    with pytest.raises(ValueError):
        suite.plan(selected=["xx9"])


def test_every_experiment_is_described_with_known_metrics():
    from eval.benchmark.experiments import EXPERIMENTS, METRICS, catalogue
    for tag in suite.tags():
        about = EXPERIMENTS[tag]
        assert about["question"] and about["why"] and about["metrics"]
        assert all(key in METRICS for key in about["metrics"]), tag
    listed = catalogue(suite.SUITE, suite.SETTINGS["benchmark"]["setups"])
    assert [e["tag"] for e in listed] == suite.tags()
    pl2 = next(e for e in listed if e["tag"] == "pl2")
    assert pl2["graded"] and pl2["models"] == {"router": "functiongemma", "answer": "gemma4:e4b"}
    kinds = {m["kind"] for m in pl2["metric_details"]}
    assert {"faithfulness", "fact_check", "similarity", "quality", "cost"} <= kinds


def test_a_run_writes_progress_results_and_releases_the_freeze(run, tmp_path):
    from data import clock
    folder, results = run
    progress = json.loads((folder / "progress.json").read_text())
    assert progress["status"] == "done" and progress["done_runs"] == progress["total_runs"]
    assert all(phase["ended_at"] and phase["seconds"] is not None for phase in progress["phases"])
    assert results["meta"]["freeze"]["changed_during_run"] is False
    assert not freeze.LOCK.exists() and clock.FROZEN is None
    default = [r for r in results["runs"] if r["variant"] == "default"]
    assert default and "pl1" in default[0]["experiments"] and "rt4" in default[0]["experiments"]
    assert progress["experiments"] == suite.tags()
    assert set(results["experiments"]) == set(suite.plan()["experiments"])
    # one versioned folder with everything: manifest, raw output, and the index of all runs
    assert (folder / "raw" / "runs.csv").is_file() and (folder / "raw" / "results.json").is_file()
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["version"] == 1 and manifest["status"] == "done" and manifest["cases"]["questions"] == 2
    assert manifest["experiments"] == suite.tags()
    index = json.loads((tmp_path / "index.json").read_text())["runs"]
    assert [(entry["version"], entry["status"]) for entry in index] == [(1, "done")]


def test_grading_is_blind_split_and_saved_per_grader(run):
    folder, _ = run
    work = grading.work(folder, "peter")
    assert work["grader"] == "Peter" and work["graders"] == ["Jonas", "Peter", "Katrine", "Kasper"]
    assert work["answers"] and all("variant" not in item and "tool_ok" not in item for item in work["answers"])
    # everybody grades the shared first answer, the rest is dealt out: every answer has a grader
    plans = {g: [i["key"] for i in grading.work(folder, g)["answers"]] for g in grading.graders()}
    shared = set.intersection(*map(set, plans.values()))
    assert len(shared) == 1
    assert set().union(*map(set, plans.values())) == {grading.run_key(r) for r in grading.graded_runs(
        grading.load_results(folder))}
    with pytest.raises(ValueError):
        grading.work(folder, "Mallory")
    key = work["answers"][0]["key"]
    with pytest.raises(ValueError):
        grading.save_answer(folder, "Peter", key, {"criteria": {"supported": 2}})
    grading.save_answer(folder, "Peter", key, {"criteria": {"correct": 1, "supported": "na"}})
    assert grading.read_grades(folder, "Peter")["answers"][key]["criteria"] == {"correct": 1, "supported": "na"}
    assert not grading.grades_path(folder, "Jonas").exists()


def test_the_pool_has_every_programme_once(run):
    folder, results = run
    pooled = grading.pools(results)
    assert set(pooled) == {"usedom"} and set(pooled["usedom"]["programmes"]) == {"ard:1", "ard:2", "zdf:3"}
    assert pooled["usedom"]["programmes"]["ard:1"]["source_text"].startswith("- [ard:1]")
    with pytest.raises(ValueError):
        grading.save_pool(folder, "Kasper", "usedom", {"ard:9": 1})
    grading.save_pool(folder, "Kasper", "usedom", {"ard:1": 1, "ard:2": 3, "zdf:3": "na"})
    assert grading.read_grades(folder, "Kasper")["pool"]["usedom"]["zdf:3"] == "na"


def test_final_results_combine_hand_pool_and_automatic_scores(run, tmp_path):
    folder, _ = run
    grading.save_pool(folder, "Kasper", "usedom", {"ard:1": 1, "ard:2": 2, "zdf:3": 3})
    grading.save_pool(folder, "Peter", "usedom", {"ard:1": 1, "ard:2": 3, "zdf:3": "na"})
    for g in ("Peter", "Jonas"):
        for item in grading.work(folder, g)["answers"]:
            grading.save_answer(folder, g, item["key"], {"criteria": {"correct": 1, "relevant": 2}})
    path = final.make_final("v001_test", tmp_path)
    assert path == folder / "final" / "final.json"
    data = json.loads(path.read_text())
    table = {row["tag"]: row for row in data["experiments"]["pl"]["table"]}
    # default found the best programme first, the others the worst first: pooled nDCG says so
    assert table["pl1"]["pooled_ndcg"]["mean"] > table["pl2"]["pooled_ndcg"]["mean"]
    assert table["pl1"]["human_correct"]["mean"] == 1.0
    assert table["pl2"]["label"] == "pl2: Fine-tuned FunctionGemma + Gemma 4 E4B"
    assert "pl1" not in data["experiments"] and data["experiments"]["pl"]["comparisons"]
    assert data["pool"]["usedom"] == {"ard:1": 1, "ard:2": 3, "zdf:3": 3}
    assert data["grading"]["agreement"]["correct"]["pairs"] >= 1
    out = path.parent
    assert (out / "tables" / "pl.csv").is_file() and (out / "heatmaps" / "pl.svg").is_file()
    assert (out / "heatmaps" / "rt4.svg").read_text().startswith("<svg")
    summary = (out / "summary.md").read_text()
    assert "## Overview" in summary and "## dm2: Router" in summary and "Pooled nDCG@5 ↑" in summary
    assert "## pl: Whole pipelines compared" in summary and "**Faithfulness: does the answer stay with its sources?**" in summary
    assert [info["tag"] for info in data["overview"]] == suite.tags()
    assert data["phases"] and data["freeze"]["frozen_at"]
    # the routing/search experiments ran without answers and still have their own numbers
    rows = {row["variant"]: row for row in data["experiments"]["rt4"]["table"]}
    silent = rows["default|no-bm25:title"]
    assert silent["pooled_ndcg"]["mean"] is not None and silent["tool_ok"]["mean"] == 1.0
    assert silent["citations_valid"]["n"] == 0 and silent["query_to_answer_seconds"]["n"] == 0
    assert silent["errors"] == 0
    assert rows["default"]["citations_valid"]["n"] > 0  # the chat itself answered (pl1, dm2 ... need it)
    assert all(run["answer"] for run in grading.graded_runs(grading.load_results(folder)))


def test_pooled_scores_count_missed_programmes():
    judged = {"a": 1, "b": 1, "c": 3}
    best = final.pooled_scores({"found": [{"uid": "a"}, {"uid": "b"}]}, judged, k=2)
    missed = final.pooled_scores({"found": [{"uid": "a"}, {"uid": "c"}]}, judged, k=2)
    assert best["pooled_ndcg"] == 1.0 and best["pooled_recall"] == 1.0
    assert missed["pooled_ndcg"] < 1.0 and missed["pooled_recall"] == 0.5 and missed["pooled_precision"] == 0.5


def test_spearman_and_heatmap():
    assert final.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
    assert final.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == -1.0
    svg = final.heatmap_svg("t", ["a"], ["x", "y"], [[0.5, None]])
    assert svg.startswith("<svg") and "0.50" in svg


def test_suite_names_are_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(grading, "results_folder", lambda: tmp_path)
    for name in ("../etc", "v001_x/../../y", "suite_x", "benchmark_x", None, "v999_missing"):
        with pytest.raises(ValueError):
            grading.suite_folder(name)


def test_weighted_kappa():
    from eval.benchmark.stats import weighted_kappa
    assert weighted_kappa([1, 2, 3], [1, 2, 3]) == 1.0
    assert weighted_kappa([1, 3], [3, 1]) < 0
    assert weighted_kappa([1, 1], [1, 1]) is None


def test_reply_language_detection():
    from eval.benchmark.language import detect, reply_language_ok
    assert detect("Her er to naturdokumentarer: **Terra X** [zdf:7] om elge, og det er en god film.") == "da"
    assert detect("Hier ist eine Sendung über die Natur, und sie ist nicht lang.") == "de"
    assert detect("Hej!") is None
    case = {"language": "da", "response_language": "en"}
    assert reply_language_ok(case, "Her er en krimi, og det er en god film som du kan se.") is False
    assert reply_language_ok(case, "Here is a crime film, and it is one you can watch.") is True


def test_context_ablation_hides_metadata():
    from retrieval import bm25
    entry = {"movie": {"uid": "ard:1", "title": "X", "description": "A secret plot", "genres": ["Krimi"]}}
    saved = bm25.HIDDEN_CONTEXT_FIELDS
    try:
        bm25.HIDDEN_CONTEXT_FIELDS = bm25.CONTEXT_GROUPS["description"]
        hidden = bm25.format_for_llm([entry])
    finally:
        bm25.HIDDEN_CONTEXT_FIELDS = saved
    assert "A secret plot" not in hidden and "No description available." in hidden and "Krimi" in hidden
    assert "A secret plot" in bm25.format_for_llm([entry])


def test_bm25_field_ablation_restores_the_weights():
    from eval.benchmark import setups

    class Index:
        fields = {"title": {"weight": 3.0}}

    class Search:
        indexes = {"ard": Index()}
        retrievers = ("bm25", "dense")

    class Router:
        use_rules = False

    variant = setups.variants(["default"], bm25_drops=["title"])[0]
    variant["answer_model"] = __import__("models.llm", fromlist=["MODEL"]).MODEL  # no model switch
    with setups.applied(variant, Search(), Router()):
        assert Index.fields["title"]["weight"] == 0.0
    assert Index.fields["title"]["weight"] == 3.0


def test_the_clock_and_guide_freeze_and_thaw(tmp_path, monkeypatch):
    from data import clock
    from data.psm import live
    monkeypatch.setattr(freeze, "LOCK", tmp_path / "lock")
    monkeypatch.setattr(freeze, "live_sources", lambda: [])
    with freeze.frozen(FakeSearch(), "suite_x") as record:
        assert clock.FROZEN is not None and live.GUIDE.frozen and freeze.lock_holder()["run"] == "suite_x"
        with pytest.raises(RuntimeError):
            with freeze.frozen(FakeSearch(), "suite_y"):
                pass
    assert clock.FROZEN is None and not live.GUIDE.frozen and freeze.lock_holder() is None
    assert record["changed_during_run"] is False


def test_versions_count_up_and_name_the_question_file(tmp_path):
    from eval.benchmark import runs
    assert runs.next_name(tmp_path).startswith("v001_")
    (tmp_path / "v001_20261125-1000").mkdir()
    (tmp_path / "v007_20261125-1100_quick").mkdir()
    assert runs.next_name(tmp_path).startswith("v008_") and runs.next_name(tmp_path, quick=True).endswith("_quick")
    assert runs.cases_version("eval/cases/catalogue_bilingual_100_v2.csv") == "v2"
    assert runs.cases_version("eval/cases/benchmark.csv") is None


def test_time_to_first_token_per_model():
    from eval.benchmark.run import model_ttft
    from eval.tracing import ollama_timing
    assert ollama_timing({"load_duration": 0, "prompt_eval_duration": 250_000_000, "eval_duration": 10**9}) == {
        "ttft_seconds": 0.25, "generate_seconds": 1.0, "load_seconds": 0.0}
    record = {"steps": [{"title": "Route query"}, {"title": "BM25 database search"}, {"title": "Write answer"}],
              "operations": [{"kind": "call", "step": 1, "ttft_seconds": 0.05},
                             {"kind": "call", "step": 2, "ttft_seconds": 0.01},  # embeddings: not a model answer
                             {"kind": "call", "step": 3, "ttft_seconds": 0.9}]}
    assert model_ttft(record) == (0.05, 0.9)
    assert model_ttft({"steps": [], "operations": []}) == (None, None)


def test_pooled_scores_count_empty_lists_and_skip_cant_assess():
    judged = {"a": 1, "b": 3}  # "x" was only graded "can't assess": it is not in judged
    empty = final.pooled_scores({"found": []}, judged, k=2)
    assert empty == {"pooled_ndcg": 0.0, "pooled_precision": 0.0, "pooled_recall": 0.0}
    # "x" first does not push "a" down, and is not counted as a miss
    condensed = final.pooled_scores({"found": [{"uid": "x"}, {"uid": "a"}]}, judged, k=2)
    assert condensed["pooled_ndcg"] == 1.0 and condensed["pooled_precision"] == 0.5
    # nothing in the pool fits: nothing to score
    assert final.pooled_scores({"found": []}, {"b": 3}, k=2)["pooled_precision"] is None


def test_a_run_is_never_reused_and_keeps_answers_as_they_come(run, tmp_path):
    folder, results = run
    # every scored answer was written at once, so a stopped run keeps them
    lines = (folder / "raw" / "answers.jsonl").read_text().splitlines()
    assert len(lines) == len(results["runs"]) and json.loads(lines[0])["variant"]
    with pytest.raises(ValueError):
        suite.run_suite("v001_test", selected=["dm2"], folder=tmp_path)  # same name: refused
    with pytest.raises(ValueError):
        suite.run_suite("my_run", selected=["dm2"], folder=tmp_path)  # not a version name
    # a folder the page made (progress.json and log.txt only) may still start
    from eval.benchmark import runs
    started = tmp_path / "v002_new"
    started.mkdir()
    (started / "progress.json").write_text("{}")
    (started / "log.txt").write_text("")
    assert runs.fresh(started) and not runs.fresh(folder)


def test_final_results_survive_missing_measurements(tmp_path, monkeypatch):
    """A run with almost nothing measured (errors, an old or cut-off run) still gives final results."""
    monkeypatch.setattr(grading, "results_folder", lambda: tmp_path)
    run = tmp_path / "v001_bare"
    (run / "raw").mkdir(parents=True)
    (run / "manifest.json").write_text("{}")
    bare = [{"variant": "default", "id": "q1"}, {"variant": "default|bm25", "id": "q1", "error": "boom"},
            {"variant": "fg_gemma", "id": "q1", "found": None}]
    (run / "raw" / "results.json").write_text(json.dumps({
        "meta": {"plan": {"experiments": {"rt1": ["default", "default|bm25"], "pl1": ["default"], "pl2": ["fg_gemma"],
                                          "zz9": []},
                          "variants": [{"name": "default", "setup": "default"}], "graded_experiments": ["pl1", "pl2"]},
                 "suite": {"base_setup": "default"}},
        "experiments": {}, "runs": bare}))
    path = final.make_final("v001_bare", tmp_path)
    data = json.loads(path.read_text())
    assert data["experiments"]["rt1"]["table"][0]["pooled_ndcg"]["mean"] is None
    assert (path.parent / "summary.md").is_file()


# ---------------------------------------------------------------------------
# What the grader can check against: the cited ids and the question set
# ---------------------------------------------------------------------------

def test_every_cited_id_is_looked_up_in_what_the_model_was_given():
    found = [{"uid": "ard:1", "title": "Usedom-Krimi"}, {"uid": "ard:2", "title": "Tatort"}]
    cited = grading.cited_programmes("Watch Tatort [ard:1] or Soko [zdf:9], again [ard:1].", found)
    assert cited == [{"uid": "ard:1", "given": True, "title": "Usedom-Krimi"},  # the title named is not this id's
                     {"uid": "zdf:9", "given": False, "title": None}]          # invented
    assert grading.cited_programmes("", found) == [] and grading.cited_programmes(None, found) == []


def test_the_grader_sees_citations_and_what_the_question_set_expects(run):
    folder, _ = run
    answers = {item["id"]: item for grader in grading.graders() for item in grading.work(folder, grader)["answers"]}
    usedom = answers["usedom"]
    assert usedom["citations"] == [{"uid": "ard:1", "given": True, "title": "Usedom-Krimi"}] or \
        usedom["citations"] == [{"uid": "zdf:3", "given": True, "title": "Soko"}]
    reference = usedom["reference"]
    assert reference["titles"] == [{"title": "Usedom", "grade": 3}]
    assert reference["requirements"] == [{"field": "source", "name": "broadcaster", "value": "ard"}]
    assert next(p for p in usedom["found"] if p["uid"] == "ard:1")["expected"] == {"title": "Usedom", "grade": 3}
    assert next(p for p in usedom["found"] if p["uid"] == "ard:2")["expected"] is None
    assert answers["hello"]["reference"]["titles"] == [] and answers["hello"]["citations"] == []
    pools = [item for grader in grading.graders() for item in grading.work(folder, grader)["pool"]]
    pool = next(item for item in pools if item["id"] == "usedom")
    assert pool["reference"]["titles"] == [{"title": "Usedom", "grade": 3}]
    assert {p["uid"]: p["expected"] for p in pool["programmes"]}["ard:1"]["grade"] == 3


def test_a_live_question_shows_the_airings_of_the_frozen_guide(run):
    folder, results = run
    raw = folder / "raw"
    cases = [{"id": "usedom", "question": "What is on Das Erste at 20:00?", "category": "live",
              "expected_titles": {}, "expected_filters": {"source": "ard", "channel": "Das Erste", "live": "2026-11-25T20:00"},
              "expected_no_results": None, "expected_answer": None, "answer_must_contain": None, "notes": "dated"}]
    (raw / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
    (raw / "live_evidence.json").write_text(json.dumps({"cases": {"usedom": {
        "timezone": "Europe/Berlin", "programmes": [{"uid": "ard:live:7", "title": "Tagesschau", "channel": "Das Erste",
                                                     "start_time": "2026-11-25T20:00:00+01:00",
                                                     "end_time": "2026-11-25T20:15:00+01:00", "description": "x"}]}},
        "missing_positive_cases": []}), encoding="utf-8")
    reference = grading.references(folder, results)["usedom"]
    assert reference["airings"] == [{"uid": "ard:live:7", "title": "Tagesschau", "channel": "Das Erste",
                                     "start_time": "2026-11-25T20:00:00+01:00", "end_time": "2026-11-25T20:15:00+01:00"}]
    assert reference["timezone"] == "Europe/Berlin" and reference["notes"] == "dated"
    assert reference["requirements"][2] == {"field": "live", "name": "on air at", "value": "2026-11-25T20:00"}
