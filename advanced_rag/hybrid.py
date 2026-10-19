"""Hybrid search: BM25 and dense results merged with reciprocal rank fusion (RRF)."""

RRF_K = 60
DENSE_RESULTS = 200


def rrf(rankings, k=RRF_K):
    scores = {}
    movies = {}
    for ranking in rankings:
        for rank, (_, movie) in enumerate(ranking, start=1):
            scores[movie["id"]] = scores.get(movie["id"], 0.0) + 1 / (k + rank)
            movies[movie["id"]] = movie

    ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
    return [(score, movies[movie_id]) for movie_id, score in ranked]


class Hybrid:
    def __init__(self, bm25_index, dense_index):
        self.bm25_index = bm25_index
        self.dense_index = dense_index
        self.movies = bm25_index.movies

    def search(self, query, limit=5):
        # bm25 scores every movie that shares a word with the query, dense only returns the closest ones
        bm25_results = self.bm25_index.search(query, limit=len(self.movies))
        dense_results = self.dense_index.search(query, limit=DENSE_RESULTS)
        return rrf([bm25_results, dense_results])[:limit]
