"""Rerank the retrieved movies with a multilingual cross-encoder."""

from sentence_transformers import CrossEncoder


MODEL_NAME = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"


class Reranker:
    def __init__(self):
        self.model = CrossEncoder(MODEL_NAME, device="cpu")

    def rerank(self, query, results, limit=5):
        if not results:
            return []

        # the cross-encoder reads the user's own request and each movie together,
        # so it also works when the request is in danish and the catalogue in english.
        # the cast is included, otherwise it can not see the actors the user asks for
        pairs = [
            (query, f"{movie['title']}. {movie['description']} {movie['genres']} {movie['cast']}")
            for _, movie in results
        ]
        scores = self.model.predict(pairs)

        movies = [movie for _, movie in results]
        reranked = sorted(zip(scores, movies), key=lambda pair: pair[0], reverse=True)
        return [(float(score), movie) for score, movie in reranked[:limit]]


def create_reranker():
    return Reranker()
