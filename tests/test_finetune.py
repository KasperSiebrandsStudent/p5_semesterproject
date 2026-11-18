"""The fine-tuning data and the router setup; no torch or model server needed."""

from finetune.common import messages, normalise, parse_call, path, read_jsonl
from finetune.evaluate import score
from models.tool import FINETUNED_PROMPT, LLM_ANSWER, SEARCH_DB, TOOLS

FIELDS = set(TOOLS[0]["function"]["parameters"]["properties"])


def rows(split):
    return read_jsonl(path("finetune/data") / f"{split}.jsonl")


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
    train = {r["question"].rstrip("?!.").casefold() for r in rows("train") + rows("val")}
    test = rows("test")
    assert test and not any(r["question"].rstrip("?!.").casefold() in train for r in test)
    titles_in_train = {r["call"]["arguments"].get("title") for r in rows("train")}
    test_titles = {r["call"]["arguments"]["title"] for r in test if "title" in r["call"]["arguments"]}
    assert test_titles and not {t.casefold() for t in test_titles} & {
        str(t).casefold() for t in titles_in_train if t}


def test_copied_values_appear_in_the_question():
    coded = {"live", "source", "audio_language", "subtitle_language", "releaseDate", "rating"}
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
