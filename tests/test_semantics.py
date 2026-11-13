import numpy as np

from eval.semantics import score_answer


class FakeEncoder:
    def encode(self, texts, **_kwargs):
        return np.asarray(
            [[1.0, 0.0] if index % 2 == 0 else [1.0, 0.0]
             for index, _text in enumerate(texts)],
            dtype=np.float32,
        )


def test_score_answer_matches_each_valid_citation_to_its_record():
    entries = [{
        "movie": {
            "uid": "PSM1:123",
            "title": "Titanic",
            "description": "A ship sinks after hitting an iceberg.",
        }
    }]

    scores = score_answer(
        "**Titanic** [PSM1:123] - A ship sinks after hitting an iceberg.",
        entries,
        encoder=FakeEncoder(),
    )

    assert scores == [{
        "uid": "PSM1:123",
        "title": "Titanic",
        "score": 1.0,
        "claim": "**Titanic** [PSM1:123] - A ship sinks after hitting an iceberg.",
    }]


def test_score_answer_ignores_unknown_citations():
    scores = score_answer(
        "**Titanic** [PSM1:999] - Unsupported record.",
        [{"movie": {"uid": "PSM1:123", "title": "Titanic", "description": "Ship"}}],
        encoder=FakeEncoder(),
    )

    assert scores == []
