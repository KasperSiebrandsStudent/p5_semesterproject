"""Contract tests at the real answer-model boundaries, independent of Ollama."""
import json
import pytest

from eval.tracing import Trace
from models.answer_language import ANSWER_LANGUAGE_INSTRUCTION

QUESTIONS = [
    "Find tyske programmer med engelske undertekster.",
    "Find German programmes with English subtitles.",
    "Zeige mir Sendungen mit englischen Untertiteln.",
    "Troba programes amb subtítols en anglès.",
]


@pytest.mark.parametrize("question", QUESTIONS)
def test_catalogue_answer_preserves_input_and_citations_with_foreign_records(monkeypatch, question):
    import retrieval.bm25 as module
    calls = []
    def model(**kwargs):
        calls.append(kwargs)
        return "**De pel·lícula** [P1]"
    monkeypatch.setattr(module, "ask_llm", model)
    uid = "3cat:dvbi+api:crid://example/1"
    context = "- ["+uid+"] "+json.dumps({
        "title":"De pel·lícula", "description":"Una història del cinema.",
        "source_psm":"3cat", "audio_languages":["ca"],
    })
    trace = Trace(question)
    answer = module.write_answer(question, context, trace, feedback="Check the record again.")
    assert len(calls) == 1  # no separate detection/translation call
    call = calls[0]
    assert call["user_input"] == question
    assert ANSWER_LANGUAGE_INSTRUCTION in call["system_prompt"]
    assert "Check the record again." in call["system_prompt"]
    assert "Use only the supplied citation references" in call["system_prompt"]
    assert "availability_evaluated_at" in call["system_prompt"]
    assert "Una història del cinema." in call["db_output"]
    assert uid not in call["db_output"]
    assert answer == "**De pel·lícula** ["+uid+"]"
    data = trace.record["steps"][-1]["data"]
    assert data["answer_language_policy"]["policy"] == "match_original_input"
    assert data["citation_reference_map"] == {"P1":uid}


@pytest.mark.parametrize("question", QUESTIONS)
def test_direct_answer_uses_same_original_input_and_language_rule(monkeypatch, question):
    import orchestrator
    calls = []
    monkeypatch.setattr(orchestrator, "generate_llm_answer", lambda **kwargs: calls.append(kwargs) or "Answer")
    trace = Trace(question)
    orchestrator.handle_direct(question, trace)
    assert len(calls) == 1
    assert calls[0]["user_input"] == question
    from models.answer_language import with_answer_language
    assert calls[0]["system_prompt"] == with_answer_language(orchestrator.DIRECT_PROMPT, question)
    assert trace.record["steps"][-1]["data"]["answer"] == "Answer"
    assert trace.record["steps"][-1]["data"]["answer_language_policy"]["language_inference"] == "local_detector"


def test_policy_metadata_is_request_local(monkeypatch):
    import orchestrator
    monkeypatch.setattr(orchestrator, "generate_llm_answer", lambda **kwargs:"Answer")
    first, second = Trace(QUESTIONS[0]), Trace(QUESTIONS[1])
    orchestrator.handle_direct(QUESTIONS[0], first)
    first.record["steps"][-1]["data"]["answer_language_policy"]["policy"] = "changed"
    orchestrator.handle_direct(QUESTIONS[1], second)
    assert second.record["steps"][-1]["data"]["answer_language_policy"]["policy"] == "match_original_input"


@pytest.mark.parametrize('question, expected', list(zip(QUESTIONS,['da','en','de','ca']))+[
    ('Find 3Cat-programmer med catalansk lyd under 30 minutter.','da'),
    ('Find ARD programmes with German audio under 30 minutes.','en')])
def test_language_detection_distinguishes_question_from_requested_audio(question,expected):
    from models.answer_language import resolve_input_language, target_language_instruction
    language=resolve_input_language(question)
    assert language['input_language']==language['answer_language']==expected
    assert '('+expected+')' in target_language_instruction(question)


@pytest.mark.parametrize('question',['','T1xC12','12345'])
def test_ambiguous_input_uses_explicit_fallback(question):
    from models.answer_language import resolve_input_language
    assert resolve_input_language(question)['input_language']=='und'
    assert resolve_input_language(question)['answer_language']=='da'
    assert resolve_input_language(question)['source']=='fallback'
