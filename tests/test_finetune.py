"""The fine-tuning data and the router setup; no torch or model server needed."""

import json
from functools import lru_cache

import httpx
import pytest

from finetune.build_dataset import build_splits, question_key
from finetune.common import load_config, messages, normalise, parse_call
from finetune.evaluate import score
from finetune.sync import CHECKS, publish
from models.query_builder import load_template, matches
from models.tool import FINETUNED_PROMPT, LLM_ANSWER, SEARCH_DB, TOOLS

FIELDS = set(TOOLS[0]["function"]["parameters"]["properties"])


@lru_cache(maxsize=1)
def dataset():
    return build_splits(load_config()["dataset"])


def rows(split):
    return dataset()[split]


def test_dataset_calls_use_only_the_tool_schema():
    for split in ("train", "val", "test"):
        for row in rows(split):
            call = row["call"]
            assert call["name"] in (SEARCH_DB, LLM_ANSWER), row
            assert set(call["arguments"]) <= FIELDS, row
            if call["name"] == LLM_ANSWER:
                assert call["arguments"] == {}
            assert row["messages"] == messages(row["question"], call)


def test_dataset_trains_with_the_prompt_the_chat_routes_with():
    first = rows("train")[0]["messages"]
    assert first[0] == {"role": "developer", "content": FINETUNED_PROMPT}
    assert first[-1]["role"] == "assistant" and first[-1]["tool_calls"][0]["type"] == "function"


def test_test_set_is_held_out_from_training():
    test = rows("test")
    questions = [question_key(row["question"]) for part in dataset().values() for row in part]
    assert test and len(questions) == len(set(questions))
    titles_in_train = {r["call"]["arguments"].get("title") for r in rows("train") + rows("val")}
    test_titles = {r["call"]["arguments"]["title"] for r in test if "title" in r["call"]["arguments"]}
    assert test_titles and not {t.casefold() for t in test_titles} & {
        str(t).casefold() for t in titles_in_train if t}


def test_copied_values_appear_in_the_question():
    coded = {"live", "source", "audio_language", "subtitle_language", "releaseDate", "rating",
             "max_duration_minutes"}
    for row in rows("train"):
        for field, value in row["call"]["arguments"].items():
            if field not in coded:
                assert str(value) in row["question"], row


def test_dataset_has_live_and_chat_examples():
    kinds = {r["kind"] for r in rows("train")}
    assert {"live_channel", "live_source", "live_topic", "chat", "title"} <= kinds
    lives = {r["call"]["arguments"]["live"] for r in rows("train") if "live" in r["call"]["arguments"]}
    assert {"now", "next", "tonight", "today", "tomorrow"} <= lives
    assert any(":" in value for value in lives)  # clock times


def test_filter_training_distinguishes_reply_language_and_plot_clues():
    for split in ("train", "test"):
        calls = {kind: [r["call"]["arguments"] for r in rows(split) if r["kind"] == kind]
                 for kind in ("title_audio", "title_subtitles", "title_reply_language", "plot_language_clue")}
        for kind, expected in (
            ("title_audio", {"title", "source", "audio_language"}),
            ("title_subtitles", {"title", "source", "subtitle_language"}),
            ("title_reply_language", {"title", "source"}),
            ("plot_language_clue", {"query", "source"}),
        ):
            assert calls[kind] and all(args.keys() == expected for args in calls[kind])


def test_dataset_covers_all_fields_and_combined_duration_requests():
    compound = {"source", "audio_language", "max_duration_minutes"}
    for split in ("train", "test"):
        calls = [r["call"]["arguments"] for r in rows(split)]
        assert {field for args in calls for field in args} == FIELDS
        assert any(compound <= args.keys() and "live" not in args for args in calls)
        assert any(compound <= args.keys() and "live" in args for args in calls)
        assert any({"source", "channel", "live", "subtitle_language"} <= args.keys() for args in calls)
        assert any({"source", "title", "subtitle_language"} <= args.keys() for args in calls)
        assert any({"source", "query", "max_duration_minutes"} <= args.keys() for args in calls)
        assert not any("live" in args and "audio_language" in args and args.get("source") == "ard"
                       for args in calls)


def test_trained_router_passes_normalized_filters_to_retrieval():
    from models.decision import DecisionModel

    router = DecisionModel.__new__(DecisionModel)
    router.finetuned = True
    router.template = load_template()
    router._generate = lambda _: "call:search_db{source:ard,audio_language:de,max_duration_minutes:30}"
    route = router.route("Anything on ARD with German audio, half an hour max?")
    assert route["tool"] == SEARCH_DB
    assert route["filters"] == {"source": "ard", "audio_language": "de", "max_duration_minutes": "30"}

    filled = router.build_filled(route["query"], route["filters"])
    programme = {"source": "ard", "audio_languages": ["de"], "duration": 1800}
    assert all(matches(programme, spec, value) for spec, value in filled)
    assert not all(matches(dict(programme, duration=1801), spec, value) for spec, value in filled)


@pytest.mark.parametrize("extra_live", [False, True])
def test_sync_promotes_only_after_exact_calls(tmp_path, extra_live):
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock GGUF")
    requests = []
    checks = iter(CHECKS)

    def handle(request):
        requests.append((request.method, request.url.path))
        if request.method == "HEAD":
            return httpx.Response(404)
        if request.url.path == "/api/create":
            return httpx.Response(200, json={"status": "success"})
        if request.url.path == "/api/chat":
            question, name, args = next(checks)
            assert json.loads(request.content)["messages"] == messages(question)
            if extra_live and "max_duration_minutes" in args:
                args = dict(args, live="00:00")
            return httpx.Response(200, json={"message": {
                "tool_calls": [{"function": {"name": name, "arguments": args}}]
            }})
        return httpx.Response(200)

    with httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(handle)) as client:
        if extra_live:
            with pytest.raises(SystemExit, match="failed the Ollama smoke checks"):
                publish(client, model, "functiongemma-p5:latest", 96)
        else:
            publish(client, model, "functiongemma-p5:latest", 96)
    assert (("POST", "/api/copy") in requests) is not extra_live
    assert requests[-1] == ("DELETE", "/api/delete")


def test_parse_call_reads_functiongemma_output():
    text = "<start_function_call>call:search_db{source:<escape>ard<escape>,live:<escape>20:00<escape>}<end_function_call>"
    assert parse_call(text) == {"name": "search_db", "arguments": {"source": "ard", "live": "20:00"}}
    assert parse_call("call:llm_answer{}") == {"name": "llm_answer", "arguments": {}}
    assert parse_call("I'm sorry, I cannot help") is None


def test_score_counts_exact_and_partial_calls():
    expected = {"name": "search_db", "arguments": {"source": "ard", "live": "20:00"}}
    assert score(expected, {"name": "search_db", "arguments": {"source": "ARD", "live": "20:00"}})["exact"]
    partial = score(expected, {"name": "search_db", "arguments": {"source": "ard"}})
    assert partial["tool"] and not partial["exact"] and 0 < partial["f1"] < 1
    assert not score(expected, None)["parsed"]
    assert score({"name": "llm_answer", "arguments": {}}, None)["f1"] == 0.0
    assert normalise(2010) == normalise("2010") and normalise(3.0) == normalise("3")


def test_router_uses_the_trained_model_and_its_prompt(monkeypatch):
    from models import decision

    class Client:
        def __init__(self, installed):
            self.installed = installed
            self.pulled = []

        def list(self):
            return {"models": [{"model": m} for m in self.installed]}

        def pull(self, model):
            self.pulled.append(model)

    trained = next(iter(decision.FINETUNED_MODELS))
    monkeypatch.setattr(decision, "client", Client([trained, decision.FALLBACK_MODEL]))
    router = decision.DecisionModel(model=trained)
    assert router.model == trained and router.system_prompt == FINETUNED_PROMPT

    # not synced yet: the chat still starts, with the untrained model and the long prompt
    fake = Client([decision.FALLBACK_MODEL])
    monkeypatch.setattr(decision, "client", fake)
    router = decision.DecisionModel(model=trained)
    assert router.model == decision.FALLBACK_MODEL
    assert router.system_prompt == decision.ROUTER_SYSTEM_PROMPT
    assert fake.pulled == []  # a trained model is never pulled from the registry


def test_questions_about_shown_results_train_the_direct_answer_in_every_language():
    for split_name in ("train", "test"):
        result = [r for r in rows(split_name) if r["kind"] == "result"]
        assert {r["language"] for r in result} == {"en", "da", "de", "ca"}
        assert all(r["call"] == {"name": "llm_answer", "arguments": {}} for r in result)


def test_before_after_report_lays_out_both_models_for_tables():
    from finetune.benchmark import before_after
    from finetune.evaluate import evaluate

    rows_ = [
        {"question": "hej", "kind": "chat", "language": "da", "call": {"name": "llm_answer", "arguments": {}}},
        {"question": "film med Tom Hanks", "kind": "cast", "language": "da",
         "call": {"name": "search_db", "arguments": {"cast": "Tom Hanks"}}},
        {"question": "movies with Tom Hanks", "kind": "cast", "language": "en",
         "call": {"name": "search_db", "arguments": {"cast": "Tom Hanks"}}},
    ]
    # the base model searches everything; the fine-tuned one gets all right but misses one argument
    base = evaluate(lambda q: {"name": "search_db", "arguments": {"query": q}}, "base", rows_)
    tuned = {"hej": {"name": "llm_answer", "arguments": {}},
             "film med Tom Hanks": {"name": "search_db", "arguments": {"cast": "Tom Hanks"}},
             "movies with Tom Hanks": {"name": "search_db", "arguments": {}}}
    finetuned = evaluate(lambda q: tuned[q], "tuned", rows_)

    report = before_after("test", base, finetuned, seed=7, commit="abc", created="2026-11-23T10:00:00+00:00")
    assert report["meta"]["questions"] == 3 and report["meta"]["base_model"] == "base"
    first = report["summary"][0]
    assert first["group"] == "all" and first["n"] == 3
    assert first["base"]["exact"] == 0 and first["finetuned"]["exact"] == round(2 / 3, 4)
    assert first["change"]["tool"] == round(1 - 2 / 3, 4)
    assert [row["group"] for row in report["summary"]][:3] == ["all", "language:da", "language:en"]
    assert report["outcomes"] == {"fixed": 2, "broken": 0, "both_right": 0, "both_wrong": 1}
    question = report["questions"][0]
    assert question["outcome"] == "fixed" and question["base"]["got"]["name"] == "search_db"
    assert report["speed"]["base"]["per_question"] is not None
    filters = report["filter_summary"][0]
    assert filters["n"] == 2
    assert filters["base"]["exact"] == 0.0
    assert filters["finetuned"]["exact"] == 0.5
    assert question["base"]["filters"] is None


def test_filter_benchmark_penalizes_invented_filters_but_ignores_search_text():
    from finetune.benchmark import filter_score

    expected = {"name": SEARCH_DB, "arguments": {"query": "crime", "source": "ard"}}
    got = {"name": SEARCH_DB, "arguments": {"query": "crime series", "source": "ard"}}
    fields = {"source", "audio_language"}
    assert filter_score(expected, got, fields)["exact"] is True
    got["arguments"]["audio_language"] = "de"
    result = filter_score(expected, got, fields)
    assert result["exact"] is False
    assert result["precision"] == 0.5
    assert result["recall"] == 1.0
    assert filter_score(expected, {"name": LLM_ANSWER, "arguments": {}}, fields)["f1"] == 0.0


def test_probe_practises_independent_language_filters_without_using_held_out_questions():
    from random import Random
    from finetune.test_train import probe_rows

    held_out = rows("val") + rows("test")
    probe = probe_rows(rows("train"), held_out, Random(7))
    questions = {question_key(row["question"]) for row in probe}
    assert len(questions) == len(probe)
    assert questions.isdisjoint(question_key(row["question"]) for row in held_out)
    for lang in ("en", "da", "de", "ca"):
        dual = [r["call"]["arguments"] for r in probe if r["kind"] == "title_audio_subtitles" and r["language"] == lang]
        assert dual and all(a["audio_language"] != a["subtitle_language"] for a in dual)
        replies = [r["call"]["arguments"] for r in probe if r["kind"] == "title_reply_language" and r["language"] == lang]
        assert replies and all(set(a) == {"title", "source"} for a in replies)
        assert any(r["kind"] == "live_source_channel_subtitles" and r["language"] == lang for r in probe)


def test_dataset_includes_zdf_catalogue_and_live_examples():
    for split in ("train", "test"):
        zdf = [r for r in rows(split) if r["call"]["arguments"].get("source") == "zdf"]
        assert any("live" in r["call"]["arguments"] for r in zdf)
        assert any("live" not in r["call"]["arguments"] for r in zdf)
        assert any("audio_language" in r["call"]["arguments"] for r in zdf)


def test_ard_one_channel_examples_cover_training_and_unseen_questions():
    train = [r for r in rows("train") if r["call"]["arguments"].get("channel", "").casefold() == "ard one"]
    test = [r for r in rows("test") if r["call"]["arguments"].get("channel", "").casefold() == "ard one"]
    assert {r["language"] for r in train} == {"en", "da", "de", "ca"}
    assert all("live" in r["call"]["arguments"] for r in train + test)
    assert test
    assert not {question_key(r["question"]) for r in train} & {question_key(r["question"]) for r in test}


def test_seeds_cover_every_configured_channel():
    from config import load_yaml

    configured = {name for source in load_yaml("psm.yaml")["sources"].values()
                  for name in source.get("channels", {})}
    seeds = [r for r in rows("train") if r["kind"] == "seed"]
    seeded = {r["call"]["arguments"].get("channel") for r in seeds}
    assert configured <= seeded
