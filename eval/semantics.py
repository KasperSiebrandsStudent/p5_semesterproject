"""Embedding-based faithfulness checks for generated, cited answers."""

import re

import numpy as np

from retrieval.dense import DEFAULT_MODEL, OllamaEncoder, movie_text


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
    citation = re.compile(r"\[" + re.escape(uid) + r"\]")
    sentences = [
        sentence.strip()
        for sentence in _SENTENCE_BOUNDARY.split(answer)
        if sentence.strip() and citation.search(sentence)
    ]
    return " ".join(sentences)


def score_answer(answer, entries, encoder=None, *, query=None, query_answer=None):
    """Score each cited answer against its matching database record.

    The encoder is injectable so the matching and cosine calculation can be
    tested without an Ollama server. Only valid citations are scored.
    """
    by_uid = {
        entry["movie"]["uid"]: entry["movie"]
        for entry in entries
    }
    cited = []
    for match in re.findall(r"\[([^\]]+)\]", answer):
        if match in by_uid and match not in cited:
            cited.append(match)

    if not cited:
        return []

    encoder = encoder or OllamaEncoder(DEFAULT_MODEL)
    pairs = []
    for uid in cited:
        claim = _answer_text_for_uid(answer, uid)
        if not claim:
            continue
        evidence = movie_text(by_uid[uid])
        pairs.append((uid, claim, evidence))

    if not pairs:
        return []

    texts = [text for _, claim, evidence in pairs for text in (claim, evidence)]
    if query and query_answer is not None:
        texts.extend((query, answer))
    vectors = np.asarray(encoder.encode(texts), dtype=np.float32)
    if len(vectors) != len(texts):
        raise ValueError("Embedding encoder returned an unexpected number of vectors")
    if len(texts) > len(pairs) * 2:
        query_answer["score"] = round(_cosine(vectors[-2], vectors[-1]), 6)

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
