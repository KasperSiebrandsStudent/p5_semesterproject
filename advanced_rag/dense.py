"""Dense search over the DVB-I movie catalogue with multilingual E5 and Chroma."""

from pathlib import Path

import chromadb
from sentence_transformers import SentenceTransformer


MODEL_NAME = "intfloat/multilingual-e5-small"
DB_PATH = Path(__file__).parent / "chroma_db"
COLLECTION = "movies"
ADD_BATCH_SIZE = 4000


class Dense:
    def __init__(self, movies):
        self.movies = {movie["id"]: movie for movie in movies}
        self.model = SentenceTransformer(MODEL_NAME, device="cpu")
        client = chromadb.PersistentClient(path=str(DB_PATH))
        self.collection = client.get_or_create_collection(COLLECTION)

        # the database is saved to disk, so only movies that are not in it yet are embedded
        stored = set(self.collection.get(include=[])["ids"])
        missing = [movie for movie in movies if movie["id"] not in stored]
        if missing:
            self.build(missing)

        # movies that are no longer in the catalogue are removed, otherwise search can return them
        removed = list(stored - set(self.movies))
        if removed:
            self.collection.delete(ids=removed)

    def build(self, movies):
        ids = [movie["id"] for movie in movies]
        # e5 expects "passage: " in front of documents and "query: " in front of queries
        texts = ["passage: " + movie["text"] for movie in movies]
        embeddings = self.model.encode(texts, show_progress_bar=True)

        for i in range(0, len(ids), ADD_BATCH_SIZE):
            self.collection.add(
                ids=ids[i:i + ADD_BATCH_SIZE],
                embeddings=embeddings[i:i + ADD_BATCH_SIZE].tolist(),
            )

    def search(self, query, limit=5):
        query_embedding = self.model.encode("query: " + query)
        results = self.collection.query(
            query_embeddings=[query_embedding.tolist()],
            n_results=limit,
        )

        # chroma returns a distance, so 1 - distance gives a score where higher is better
        return [
            (1 - distance, self.movies[movie_id])
            for movie_id, distance in zip(results["ids"][0], results["distances"][0])
        ]


def create_dense_index(movies):
    return Dense(movies)
