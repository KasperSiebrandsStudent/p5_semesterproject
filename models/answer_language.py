"""Shared, request-local language rule for user-facing generated answers.

The model infers the question language from the original user message. This
module does not claim to detect or verify a language code, and adds no model call.
"""

ANSWER_LANGUAGE_POLICY = {
    "policy": "match_original_input",
    "language_inference": "answer_model",
    "ambiguous_input_fallback": "da",
}

ANSWER_LANGUAGE_INSTRUCTION = (
    "\nAnswer language: write all user-facing explanations, recommendations and "
    "availability or missing-data caveats in the language of the ORIGINAL user "
    "question supplied as User input. Infer that language from the question's "
    "phrasing, not from database records, rewritten search terms, provider names "
    "or the language of these system instructions. A request for German audio "
    "or English subtitles is a content filter, not an answer-language choice. "
    "For example, a Danish question about German programmes needs a Danish "
    "answer; an English question needs an English answer even with Catalan records. "
    "Keep programme titles, citation references, identifiers and URLs exactly "
    "as supplied. Do not translate programme titles. If the input is only a "
    "title or identifier and its language cannot be inferred, use Danish."
)


def with_answer_language(system_prompt):
    return system_prompt + ANSWER_LANGUAGE_INSTRUCTION


def record_answer_language(trace):
    trace.add(answer_language_policy=dict(ANSWER_LANGUAGE_POLICY))
