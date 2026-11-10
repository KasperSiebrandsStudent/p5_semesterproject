import numpy as np

from retrieval.dense import BGERetriever
from retrieval.fusion import reciprocal_rank_fusion


class FakeEncoder:
    def encode(self, texts, **kwargs):
        vectors = {
            "Sea blue sea": [1.0, 0.0],
            "Desert red desert": [0.0, 1.0],
            "sea": [1.0, 0.0],
        }
        return np.array([vectors[text] for text in texts], dtype=np.float32)


MOVIES = [
    {"uid": "PSM1:1", "title": "Sea", "description": "blue sea"},
    {"uid": "PSM1:2", "title": "Desert", "description": "red desert"},
]


def test_bge_retriever_returns_semantically_nearest_movie():
    retriever = BGERetriever(MOVIES, encoder=FakeEncoder())
    hits = retriever.search("sea", limit=1)
    assert hits[0][1]["title"] == "Sea"
    assert hits[0][0] == 1.0


def test_rrf_does_not_depend_on_branch_score_scales():
    lexical = [(100.0, MOVIES[1]), (1.0, MOVIES[0])]
    dense = [(0.2, MOVIES[0]), (0.1, MOVIES[1])]
    hits = reciprocal_rank_fusion(lexical, dense)
    assert [movie["title"] for _, movie in hits] == ["Sea", "Desert"]


def test_rrf_deduplicates_a_movie_found_by_both_branches():
    hits = reciprocal_rank_fusion(
        [(1.0, MOVIES[0])],
        [(1.0, MOVIES[0]), (0.5, MOVIES[1])],
    )
    assert [movie["uid"] for _, movie in hits] == ["PSM1:1", "PSM1:2"]
