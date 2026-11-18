"""Embedding-based faithfulness checks for generated, cited answers."""

import re

import numpy as np

from retrieval.dense import DEFAULT_MODEL, OllamaEncoder, movie_text
from eval.citations import citations, cited_text


_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n+")


def _cosine(left, right):
    left = np.asarray(left, dtype=np.float32)
    right = np.asarray(right, dtype=np.float32)
    left_norm = np.linalg.norm(left)
    right_norm = np.linalg.norm(right)
    if left_norm == 0 or right_norm == 0:
        raise ValueError("Cannot calculate semantic faithfulness for a zero vector")
    return float(np.dot(left, right) / (left_norm * right_norm))


def _answer_text_for_uid(answer, uid):
    """Return answer sentences carrying a citation for one database record."""
    return cited_text(answer, uid)


def score_answer(answer, entries, encoder=None):
    """Score each cited answer against its matching database record.

    The encoder is injectable so the matching and cosine calculation can be
    tested without an Ollama server. Only valid citations are scored.
    """
    by_uid = {
        entry["movie"]["uid"]: entry["movie"]
        for entry in entries
    }
    cited = []
    for match in citations(answer):
        if match in by_uid and match not in cited:
            cited.append(match)

    if not cited:
        return []

    encoder = encoder or OllamaEncoder(DEFAULT_MODEL)
    pairs = []
    for uid in cited:
        claim = _answer_text_for_uid(answer, uid)
        if not re.sub(r"\[[^\]]+\]", "", claim).strip(" .!?-–—*:\t\n"):
            continue
        movie = by_uid[uid]
        evidence = movie_text(movie)
        # Search text alone omits facts such as duration and languages.
        for field in ("source", "duration", "duration_s", "audio_languages", "subtitle_languages", "programme_url"):
            value = movie.get(field)
            if value is not None and value != "" and value != []:
                evidence += f"\n{field}: {value}"
        pairs.append((uid, claim, evidence))

    if not pairs:
        return []

    vectors = np.asarray(
        encoder.encode(
            [text for _, claim, evidence in pairs for text in (re.sub(r"\[[^\]]+\]", "", claim).strip(), evidence)]
        ),
        dtype=np.float32,
    )
    if len(vectors) != len(pairs) * 2:
        raise ValueError("Embedding encoder returned an unexpected number of vectors")

    scores = []
    for pair_index, (uid, claim, _evidence) in enumerate(pairs):
        vector_index = pair_index * 2
        scores.append({
            "uid": uid,
            "title": by_uid[uid]["title"],
            "score": round(
                _cosine(vectors[vector_index], vectors[vector_index + 1]),
                6,
            ),
            "claim": claim,
        })
    return scores


__all__ = ["score_answer"]
