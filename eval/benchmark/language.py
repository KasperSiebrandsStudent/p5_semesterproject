"""Which language an answer is written in, without a model.

The automatic reply-language check of the benchmark: an answer must be in the
reply language chosen in the chat, or, when none was chosen, in the language
of the question. Programme titles, names and citations stay in their own
language, so they are removed before the words are counted.

Each language has a list of short, frequent words (articles, pronouns,
prepositions). The language with the most of them wins; with fewer than
MIN_HITS such words in the whole answer the check says "unknown" (None).
"""

import re

COMMON_WORDS = {
    "en": "the and is are was were you your this that with for not have has it of to in on what which there here "
          "about from can will would also film show programme series",
    "da": "og er det den der til af en et ikke jeg du har med som på for kan vil om her også hvad hvilke men "
          "fra eller programmet filmen serien handler",
    "de": "und ist das die der ein eine nicht ich sie es mit für auf von zu den dem auch wird kann gibt hier "
          "über oder sendung handelt",
    "ca": "i és el la els les un una no amb per al del que són també hi ha aquí sobre programa pel·lícula sèrie "
          "tracta",
}
WORDS = {language: set(text.split()) for language, text in COMMON_WORDS.items()}
MIN_HITS = 3

# what is not the answer's own language: **bold titles**, "quoted titles", [citations], links
NOT_PROSE = re.compile(r"\*\*[^*]+\*\*|\"[^\"]+\"|„[^“]+“|«[^»]+»|\[[^\]]*\]|https?://\S+")


def detect(text):
    """The language code with the most common words in the text, or None when too few."""
    words = re.findall(r"[^\W\d_]+(?:·[^\W\d_]+)?", NOT_PROSE.sub(" ", str(text or "")).casefold())
    counts = {language: sum(word in common for word in words) for language, common in WORDS.items()}
    best = max(counts, key=counts.get)
    if counts[best] < MIN_HITS:
        return None
    # a tie between two languages says nothing
    if sorted(counts.values())[-2] == counts[best]:
        return None
    return best


def expected_language(case):
    """The language the answer should be in: the chosen reply language, else the question's."""
    return case.get("response_language") or case.get("language")


def reply_language_ok(case, answer):
    """True or False when the answer's language can be told and an expected language is known, else None."""
    expected = expected_language(case)
    found = detect(answer)
    if not expected or expected not in WORDS or found is None:
        return None
    return found == expected
