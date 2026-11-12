"""Shared, request-local language rule for user-facing generated answers.

A seeded local detector supplies an explicit target language. Detection is an
estimate; unclear or very short input uses a documented Danish fallback.
"""

from functools import lru_cache
import re


ANSWER_LANGUAGE_POLICY = {
    "policy": "match_original_input",
    "language_inference": "local_detector",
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



@lru_cache(maxsize=1)
def _factory():
    from langdetect import DetectorFactory, PROFILES_DIRECTORY
    factory = DetectorFactory()
    factory.load_profile(PROFILES_DIRECTORY)
    factory.seed = 0
    return factory


def resolve_input_language(question):
    from langdetect.lang_detect_exception import LangDetectException
    code, score = 'und', None
    if len(re.findall(r"[^\W\d_]+", question, re.UNICODE)) >= 3:
        try:
            detector = _factory().create()
            detector.append(question)
            ranked = detector.get_probabilities()
            if ranked:
                score = ranked[0].prob
                gap = score-(ranked[1].prob if len(ranked)>1 else 0)
                if score >= .65 and gap >= .20:
                    code = ranked[0].lang
        except LangDetectException:
            pass
    return {'input_language':code, 'answer_language':code if code!='und' else 'da',
            'source':'local_detector' if code!='und' else 'fallback',
            'detector_score':round(score,4) if score is not None else None}


def target_language_instruction(question):
    context = resolve_input_language(question)
    code = context['answer_language']
    name = {'da':'Danish','en':'English','de':'German','ca':'Catalan','es':'Spanish',
            'sv':'Swedish','no':'Norwegian','fr':'French','it':'Italian','nl':'Dutch'}.get(code, code)
    instruction = f"\nRequired output language: {name} ({code}). Write all generated prose in this language."
    if code == 'da':
        instruction += ' Use Danish words and grammar, not Swedish or Norwegian.'
    return instruction


def with_answer_language(system_prompt, question):
    return system_prompt + ANSWER_LANGUAGE_INSTRUCTION + target_language_instruction(question)


def record_answer_language(trace, question):
    trace.add(answer_language_policy={**ANSWER_LANGUAGE_POLICY, **resolve_input_language(question)})
