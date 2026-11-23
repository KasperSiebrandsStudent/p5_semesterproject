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


def test_rrf_prioritizes_an_exact_title():
    hits = reciprocal_rank_fusion(
        [(1.0, MOVIES[1]), (0.5, MOVIES[0])],
        [(1.0, MOVIES[1]), (0.5, MOVIES[0])], query="Sea",
    )
    assert [movie["uid"] for _, movie in hits] == ["PSM1:1", "PSM1:2"]


def _abcd():
    return [{"uid": letter} for letter in "abcd"]


def test_weighted_rrf_breaks_a_mirrored_tie():
    a, b, c, d = _abcd()
    bm25 = [(1.0, m) for m in (a, b, c, d)]
    dense = [(1.0, m) for m in (d, c, b, a)]

    plain = reciprocal_rank_fusion(bm25, dense)
    assert plain[0][0] == plain[1][0]  # a and d tie without weights

    title_like = reciprocal_rank_fusion(bm25, dense, weights=[1.0, 0.5])
    assert title_like[0][1]["uid"] == "a"  # BM25's first wins

    plot_like = reciprocal_rank_fusion(bm25, dense, weights=[0.5, 1.0])
    assert plot_like[0][1]["uid"] == "d"  # the embedding's first wins


def test_search_mode_takes_the_first_filled_field_in_the_config():
    from retrieval.fusion import search_mode

    assert search_mode("", {"title": "Tatort"}) == "title"
    assert search_mode("crime", {"title": "Tatort"}) == "title"
    assert search_mode("", {"description": "a murder by the sea"}) == "description"
    assert search_mode("nature", {"keywords": "nature"}) == "keywords"
    assert search_mode("boats", {}) == "query"
    assert search_mode("", {"cast": "Tom Hanks"}) == "default"


def test_mode_weights_come_from_fusion_yaml():
    from retrieval.fusion import MODE_WEIGHTS, mode_weights

    assert mode_weights("title") == {
        "bm25": float(MODE_WEIGHTS["title"]["bm25"]),
        "dense": float(MODE_WEIGHTS["title"]["dense"]),
    }
    assert mode_weights("unknown") == mode_weights("default")
    assert mode_weights("title") == {"bm25": 1.0, "dense": 0.5}
    assert mode_weights("keywords") == {"bm25": 0.5, "dense": 1.0}


def test_search_excludes_cached_trailers_unless_requested():
    from retrieval.bm25 import BM25Search
    from retrieval.bm25_core import BM25

    search = BM25Search.__new__(BM25Search)
    search.dense = False
    search.indexes = {'ARD': BM25([
        {'uid': 'ARD:1', 'title': 'Trailer: Tatort', 'description': 'crime'},
        {'uid': 'ARD:2', 'title': 'Trailer Es geht um Luis', 'description': 'crime'},
        {'uid': 'ARD:3', 'title': 'Tatort', 'description': 'crime'},
    ])}
    normal = search.search_rankings([], limit_per_source=10)['ARD']['rrf']
    assert [movie['uid'] for _, movie in normal] == ['ARD:3']
    requested = search.search_rankings([({'mode': 'search'}, 'trailer')], limit_per_source=10)['ARD']['rrf']
    assert {movie['uid'] for _, movie in requested} == {'ARD:1', 'ARD:2'}
